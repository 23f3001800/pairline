"""High-risk GitHub tools, served as MCP on AgentCore Runtime.

Agents never hold a token that can merge. They push to agent/* branches with
a weak local token, and call these tools through the AgentCore Gateway URL:

  merge_pull_request   merge an agent/* pull request into the default branch
  create_release       tag and publish a release
  deploy               run the repo's deploy workflow (workflow_dispatch)

The strong credential is a GitHub App's private key, kept in AgentCore
Identity (an API key credential provider). On each call this server gets
its workload access token, reads the key, mints a 9-minute app JWT and
trades it for an installation token scoped to the one repository. Nothing is
cached on disk. Branch rulesets on GitHub let only this app update the
default branch (scripts/github_setup.py).

Environment (set by scripts/deploy_gateway.py):
  PAIRLINE_GITHUB_APP_ID        the app's id
  PAIRLINE_KEY_PROVIDER         API key credential provider name
  PAIRLINE_WORKLOAD_NAME        this runtime's workload identity name
  PAIRLINE_ALLOWED_REPOS        owner/name,owner/name
  AWS_REGION                    set by the runtime

Run locally (tests use a fake key source): python -m release_tools.server
"""

from __future__ import annotations

import base64
import logging
import os
import re
import time
from collections.abc import Callable
from typing import Literal

import httpx
import jwt
from mcp.server.mcpserver import MCPServer

logger = logging.getLogger("pairline.release_tools")
API = "https://api.github.com"
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
AGENT_BRANCH = "agent/"
PERMISSIONS = {"contents": "write", "pull_requests": "write", "actions": "write"}


class ToolRefused(Exception):
    """A request these tools won't carry out; the message says why."""


def identity_key_source() -> str:
    """The GitHub App private key, from AgentCore Identity."""
    import boto3

    region = os.environ.get("AWS_REGION", "ap-southeast-2")
    client = boto3.client("bedrock-agentcore", region_name=region)
    token = client.get_workload_access_token(
        workloadName=os.environ["PAIRLINE_WORKLOAD_NAME"]
    )["workloadAccessToken"]
    key = client.get_resource_api_key(
        workloadIdentityToken=token,
        resourceCredentialProviderName=os.environ["PAIRLINE_KEY_PROVIDER"],
    )["apiKey"]
    return decode_key(key)


def decode_key(stored: str) -> str:
    """Stored base64-encoded (one line); accept a raw PEM too."""
    if stored.lstrip().startswith("-----BEGIN"):
        return stored
    return base64.b64decode(stored).decode()


class GitHub:
    def __init__(
        self,
        app_id: str,
        key_source: Callable[[], str],
        allowed_repos: set[str],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.app_id = app_id
        self.key_source = key_source
        self.allowed = {r.lower() for r in allowed_repos}
        self.transport = transport

    def _client(self, token: str) -> httpx.Client:
        return httpx.Client(
            base_url=API,
            transport=self.transport,
            timeout=20,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "pairline-release-tools",
            },
        )

    def check_repo(self, repo: str) -> str:
        if not REPO.fullmatch(repo) or repo.lower() not in self.allowed:
            raise ToolRefused(f"{repo} is not a repository these tools may change.")
        return repo

    def repo_token(self, repo: str) -> str:
        """An installation token for this one repository (about an hour)."""
        now = int(time.time())
        app_jwt = jwt.encode(
            {"iat": now - 60, "exp": now + 540, "iss": self.app_id},
            self.key_source(),
            algorithm="RS256",
        )
        with self._client(app_jwt) as c:
            found = c.get(f"/repos/{repo}/installation")
            if found.status_code == 404:
                raise ToolRefused(
                    f"The Pairline GitHub App is not installed on {repo}."
                )
            found.raise_for_status()
            minted = c.post(
                f"/app/installations/{found.json()['id']}/access_tokens",
                json={"repositories": [repo.split("/")[1]], "permissions": PERMISSIONS},
            )
            minted.raise_for_status()
            return minted.json()["token"]

    def merge(
        self, repo: str, number: int, method: str, expected_head_sha: str | None
    ) -> str:
        repo = self.check_repo(repo)
        with self._client(self.repo_token(repo)) as c:
            pr = c.get(f"/repos/{repo}/pulls/{number}")
            if pr.status_code == 404:
                raise ToolRefused(f"No pull request #{number} in {repo}.")
            pr.raise_for_status()
            pr = pr.json()
            default = pr["base"]["repo"]["default_branch"]
            if pr["state"] != "open":
                raise ToolRefused(f"#{number} is {pr['state']}, not open.")
            if not pr["head"]["ref"].startswith(AGENT_BRANCH):
                raise ToolRefused(
                    f"#{number} comes from {pr['head']['ref']}; only agent/* branches "
                    "are merged here."
                )
            if pr["head"]["repo"]["full_name"].lower() != repo.lower():
                raise ToolRefused("Pull requests from forks are not merged here.")
            if pr["base"]["ref"] != default:
                raise ToolRefused(
                    f"#{number} targets {pr['base']['ref']}, not {default}."
                )
            sha = pr["head"]["sha"]
            if expected_head_sha and expected_head_sha != sha:
                raise ToolRefused(
                    f"#{number} changed since it was reviewed (head is now {sha[:12]})."
                )
            done = c.put(
                f"/repos/{repo}/pulls/{number}/merge",
                json={"merge_method": method, "sha": sha},
            )
            if done.status_code in (405, 409, 422):
                raise ToolRefused(
                    f"GitHub refused the merge: {done.json().get('message')}"
                )
            done.raise_for_status()
            return (
                f"Merged #{number} into {default} ({method}): {done.json()['sha'][:12]}"
            )

    def release(self, repo: str, tag: str, name: str, notes: str, target: str) -> str:
        repo = self.check_repo(repo)
        if not re.fullmatch(r"v?\d+\.\d+\.\d+([-.][A-Za-z0-9.]+)?", tag):
            raise ToolRefused("Use a version tag such as v1.2.0.")
        with self._client(self.repo_token(repo)) as c:
            made = c.post(
                f"/repos/{repo}/releases",
                json={
                    "tag_name": tag,
                    "name": name or tag,
                    "body": notes,
                    "target_commitish": target,
                },
            )
            if made.status_code == 422:
                raise ToolRefused(
                    f"GitHub refused the release: {made.json().get('message')}"
                )
            made.raise_for_status()
            return f"Released {tag}: {made.json()['html_url']}"

    def deploy(self, repo: str, workflow: str, ref: str, inputs: dict[str, str]) -> str:
        repo = self.check_repo(repo)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}\.ya?ml", workflow):
            raise ToolRefused("Give the workflow file name, such as deploy.yml.")
        with self._client(self.repo_token(repo)) as c:
            run = c.post(
                f"/repos/{repo}/actions/workflows/{workflow}/dispatches",
                json={"ref": ref, "inputs": inputs},
            )
            if run.status_code in (404, 422):
                raise ToolRefused(
                    f"Couldn't start {workflow} on {ref}: {run.json().get('message')}"
                )
            run.raise_for_status()
            return f"Started {workflow} on {ref} in {repo}."


def build_server(github: GitHub) -> MCPServer:
    mcp = MCPServer(
        "pairline-release-tools",
        instructions=(
            "Merge, release and deploy for repositories whose default branch "
            "only this service may change. Push your work to an agent/* branch "
            "and open a pull request first."
        ),
    )

    def run(action: Callable[[], str]) -> str:
        try:
            return action()
        except ToolRefused as why:
            return f"Refused: {why}"
        except httpx.HTTPError as err:
            logger.warning("github call failed: %s", err)
            return (
                "GitHub couldn't be reached or returned an error; nothing was changed."
            )
        except Exception as err:  # keep the service up; say what kind of failure
            logger.exception("release tool failed")
            return f"The release service failed ({type(err).__name__}); nothing was changed."

    @mcp.tool()
    def merge_pull_request(
        repo: str,
        number: int,
        method: Literal["squash", "merge", "rebase"] = "squash",
        expected_head_sha: str | None = None,
    ) -> str:
        """Merge an open pull request from an agent/* branch into the default branch.

        repo is owner/name. Pass expected_head_sha (the commit you reviewed) so
        nothing pushed after your review gets merged.
        """
        return run(lambda: github.merge(repo, number, method, expected_head_sha))

    @mcp.tool()
    def create_release(
        repo: str, tag: str, name: str = "", notes: str = "", target: str = "main"
    ) -> str:
        """Create a tag and a published release, e.g. tag v1.2.0, on target."""
        return run(lambda: github.release(repo, tag, name, notes, target))

    @mcp.tool()
    def deploy(
        repo: str,
        workflow: str = "deploy.yml",
        ref: str = "main",
        inputs: dict[str, str] | None = None,
    ) -> str:
        """Run the repository's deploy workflow (it must allow workflow_dispatch)."""
        return run(lambda: github.deploy(repo, workflow, ref, inputs or {}))

    return mcp


def from_env() -> MCPServer:
    repos = {
        r.strip() for r in os.environ["PAIRLINE_ALLOWED_REPOS"].split(",") if r.strip()
    }
    return build_server(
        GitHub(os.environ["PAIRLINE_GITHUB_APP_ID"], identity_key_source, repos)
    )


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    # AgentCore Runtime's MCP contract: 0.0.0.0:8000/mcp, stateless streamable HTTP.
    app = from_env().streamable_http_app(
        stateless_http=True, json_response=True, host="0.0.0.0"
    )
    uvicorn.run(app, host="0.0.0.0", port=8000)
