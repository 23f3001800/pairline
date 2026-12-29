"""Set up GitHub so only the Gateway can merge, release and deploy.

  1. app        Create the "pairline release" GitHub App from a manifest (you
                click "Create" in your browser), store its private key in
                AgentCore Identity (an API key credential provider), and
                install it on the repo (one more click). The key is never
                written to disk; only the app id and slug go to .env.
  2. rulesets   Two branch rulesets on the repo, bypassed only by that app:
                - the default branch: no updates, deletions or force pushes;
                - every other branch except agent/*: no creating, updating or
                  deleting.
                So a local token (yours or an agent's) can push agent/*
                branches and open pull requests, but can't merge.
  3. check      Prove it: try to update the default branch with a local
                token (GITHUB_TOKEN_AGENT, else your gh login) and expect a
                refusal.

Run (needs `gh auth login` as the repo owner and AWS_PROFILE):
  set -a; . ./.env; set +a
  uv run python scripts/github_setup.py app
  uv run python scripts/github_setup.py finish --slug <slug> --app-id <id>  # if app timed out
  uv run python scripts/github_setup.py rulesets
  uv run python scripts/github_setup.py check
  uv run python scripts/github_setup.py remove-rulesets   # undo step 2
"""

import argparse
import base64
import html
import http.server
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import boto3
import httpx
import jwt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from deploy_relay import write_env

REGION = os.getenv("AWS_REGION", "ap-southeast-2")
PROVIDER = os.getenv("PAIRLINE_KEY_PROVIDER", "pairline-github-app")
RULESETS = ("pairline: only the release app updates the default branch",
            "pairline: agents push only to agent/*")  # fmt: skip


def repo() -> str:
    name = os.getenv("PAIRLINE_GITHUB_REPO")
    if name:
        return name
    out = subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        capture_output=True, text=True, check=True, cwd=ROOT,
    )  # fmt: skip
    return out.stdout.strip()


def gh_api(method: str, path: str, body: dict | None = None) -> dict | list:
    cmd = ["gh", "api", "-X", method, path]
    if body is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(
        cmd,
        check=False,
        input=json.dumps(body) if body else None,
        capture_output=True,
        text=True,
    )
    if out.returncode:
        raise SystemExit(f"gh api {method} {path} failed: {out.stderr.strip()}")
    return json.loads(out.stdout) if out.stdout.strip() else {}


# ------------------------------------------------------------ 1. the app


def manifest(name: str, repo_url: str, redirect: str) -> dict:
    return {
        "name": name,
        "url": repo_url,
        "redirect_url": redirect,
        "public": False,
        "hook_attributes": {"url": "https://example.invalid/hook", "active": False},
        "default_permissions": {
            "contents": "write",
            "pull_requests": "write",
            "actions": "write",
            "metadata": "read",
        },
        "default_events": [],
    }


def catch_code(port: int, form: str) -> str:
    """Serve the manifest form on 127.0.0.1 and wait for GitHub's redirect."""
    got: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(url.query)
            if url.path == "/callback" and query.get("state") == [form_state]:
                got["code"] = query["code"][0]
                page = (
                    "<p>Done. You can close this tab and go back to the terminal.</p>"
                )
            elif url.path == "/":
                page = form
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(
        f"Open http://127.0.0.1:{port}/ in your browser and click Create GitHub App.",
        flush=True,
    )
    while "code" not in got:
        time.sleep(0.3)
    server.shutdown()
    return got["code"]


form_state = secrets.token_urlsafe(16)


def store_key(pem: str) -> None:
    """Into AgentCore Identity, base64 on one line; replaces an older key."""
    control = boto3.client("bedrock-agentcore-control", region_name=REGION)
    key = base64.b64encode(pem.encode()).decode()
    try:
        control.create_api_key_credential_provider(name=PROVIDER, apiKey=key)
    except control.exceptions.ConflictException:
        control.update_api_key_credential_provider(name=PROVIDER, apiKey=key)
    except control.exceptions.ValidationException as err:
        if "already exists" not in str(err):
            raise
        control.update_api_key_credential_provider(name=PROVIDER, apiKey=key)
    print(
        f"Private key stored in AgentCore Identity as {PROVIDER!r} (not on disk).",
        flush=True,
    )


def wait_for_install(app_id: str, pem: str, name: str, slug: str) -> int:
    print(
        f"Now install it on {name} only: https://github.com/apps/{slug}/installations/new",
        flush=True,
    )
    for _ in range(600):
        now = int(time.time())
        token = jwt.encode(
            {"iat": now - 60, "exp": now + 540, "iss": app_id}, pem, algorithm="RS256"
        )
        found = httpx.get(
            f"https://api.github.com/repos/{name}/installation",
            headers={"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json"},
        )  # fmt: skip
        if found.status_code == 200:
            return found.json()["id"]
        time.sleep(2)
    raise SystemExit("The app wasn't installed on the repo within 20 minutes.")


def make_app(port: int) -> None:
    name = repo()
    redirect = f"http://127.0.0.1:{port}/callback"
    app_name = f"pairline-release-{secrets.token_hex(3)}"
    data = html.escape(
        json.dumps(manifest(app_name, f"https://github.com/{name}", redirect))
    )
    form = (
        "<!doctype html><title>Pairline: create the release app</title>"
        f"<p>This creates the GitHub App <b>{app_name}</b>, private, with no webhook, "
        f"that may write code, pull requests and Actions on repos you install it on. "
        "Only the AgentCore Runtime will hold its key.</p>"
        f'<form action="https://github.com/settings/apps/new?state={form_state}" method="post">'
        f'<input type="hidden" name="manifest" value="{data}">'
        "<button>Create GitHub App</button></form>"
    )
    code = catch_code(port, form)
    made = httpx.post(f"https://api.github.com/app-manifests/{code}/conversions")
    made.raise_for_status()
    app = made.json()
    pem, app_id, slug = app["pem"], str(app["id"]), app["slug"]
    store_key(pem)
    install_id = wait_for_install(app_id, pem, name, slug)
    del pem, app
    write_env(
        {
            "PAIRLINE_GITHUB_REPO": name,
            "PAIRLINE_GITHUB_APP_ID": app_id,
            "PAIRLINE_GITHUB_APP_SLUG": slug,
            "PAIRLINE_GITHUB_INSTALLATION_ID": str(install_id),
            "PAIRLINE_KEY_PROVIDER": PROVIDER,
        }
    )
    print(f"App {slug} (id {app_id}) installed on {name}; ids saved to .env.")


def finish(slug: str, app_id: str) -> None:
    """After a timeout: save the ids (no key needed).

    A private app is invisible to GitHub's API without its key, so take the
    App ID from its settings page (github.com/settings/apps/<slug>); it is not
    a secret. Whether the app is installed is checked by the release tools
    themselves: without an install they answer "not installed".
    """
    if not app_id.isdigit():
        raise SystemExit("--app-id is the number shown as App ID on the app's page.")
    write_env(
        {
            "PAIRLINE_GITHUB_REPO": repo(),
            "PAIRLINE_GITHUB_APP_ID": app_id,
            "PAIRLINE_GITHUB_APP_SLUG": slug,
            "PAIRLINE_KEY_PROVIDER": PROVIDER,
        }
    )
    print(f"Saved app {slug} (id {app_id}) to .env.")
    print(
        f"Install it on {repo()} only: https://github.com/apps/{slug}/installations/new"
    )


# -------------------------------------------------------- 2. the rulesets


def ruleset_bodies(app_id: int) -> list[dict]:
    bypass = [
        {"actor_id": app_id, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    return [
        {
            "name": RULESETS[0],
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": bypass,
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
            "rules": [
                {"type": "update"},
                {"type": "deletion"},
                {"type": "non_fast_forward"},
            ],
        },
        {
            "name": RULESETS[1],
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": bypass,
            "conditions": {
                "ref_name": {
                    "include": ["~ALL"],
                    "exclude": ["~DEFAULT_BRANCH", "refs/heads/agent/**"],
                }
            },
            "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}],
        },
    ]


def set_rulesets() -> None:
    name, app_id = repo(), int(os.environ["PAIRLINE_GITHUB_APP_ID"])
    existing = {r["name"]: r["id"] for r in gh_api("GET", f"/repos/{name}/rulesets")}
    for body in ruleset_bodies(app_id):
        if body["name"] in existing:
            gh_api("PUT", f"/repos/{name}/rulesets/{existing[body['name']]}", body)
        else:
            gh_api("POST", f"/repos/{name}/rulesets", body)
        print(f"Ruleset set: {body['name']}")


def remove_rulesets() -> None:
    name = repo()
    for r in gh_api("GET", f"/repos/{name}/rulesets"):
        if r["name"] in RULESETS:
            gh_api("DELETE", f"/repos/{name}/rulesets/{r['id']}")
            print(f"Ruleset removed: {r['name']}")


# ----------------------------------------------------------- 3. the check


def check() -> None:
    """A local token must not be able to move the default branch."""
    name = repo()
    token = os.getenv("GITHUB_TOKEN_AGENT")
    who = "GITHUB_TOKEN_AGENT"
    if not token:
        token = subprocess.run(
            ["gh", "auth", "token"], capture_output=True, text=True, check=True
        ).stdout.strip()
        who = "your gh login (stronger than an agent's token)"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    info = httpx.get(f"https://api.github.com/repos/{name}", headers=h).json()
    default = info["default_branch"]
    head = httpx.get(
        f"https://api.github.com/repos/{name}/git/ref/heads/{default}", headers=h
    ).json()["object"]["sha"]
    # Same commit: a no-op update, still refused by the ruleset.
    tried = httpx.patch(
        f"https://api.github.com/repos/{name}/git/refs/heads/{default}",
        headers=h,
        json={"sha": head, "force": False},
    )
    other = httpx.post(
        f"https://api.github.com/repos/{name}/git/refs",
        headers=h,
        json={"ref": f"refs/heads/not-agent-{secrets.token_hex(3)}", "sha": head},
    )
    ok_branch = f"agent/check-{secrets.token_hex(3)}"
    allowed = httpx.post(
        f"https://api.github.com/repos/{name}/git/refs",
        headers=h,
        json={"ref": f"refs/heads/{ok_branch}", "sha": head},
    )
    if allowed.status_code == 201:
        httpx.delete(
            f"https://api.github.com/repos/{name}/git/refs/heads/{ok_branch}", headers=h
        )
    print(f"With {who}:")
    print(
        f"  update {default}: HTTP {tried.status_code} {tried.json().get('message', '')}"
    )
    print(f"  create a non-agent branch: HTTP {other.status_code}")
    print(f"  create {ok_branch}: HTTP {allowed.status_code}")
    if tried.status_code < 400 or other.status_code < 400 or allowed.status_code != 201:
        raise SystemExit("FAIL: the rulesets don't hold.")
    print("PASS: a local token can push agent/* but can't touch the default branch.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "step", choices=["app", "finish", "rulesets", "check", "remove-rulesets"]
    )
    parser.add_argument("--port", type=int, default=7809)
    parser.add_argument("--slug", help="for finish: the app's slug")
    parser.add_argument("--app-id", help="for finish: the App ID from its page")
    args = parser.parse_args()
    {"app": lambda: make_app(args.port), "finish": lambda: finish(args.slug, args.app_id or ""), "rulesets": set_rulesets, "check": check,
     "remove-rulesets": remove_rulesets}[args.step]()  # fmt: skip


if __name__ == "__main__":
    main()
