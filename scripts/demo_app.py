"""End-to-end check of the web app: a real browser calls the real agent.

    cd pairline-app && pnpm build && cd ..
    set -a; . ./.env; set +a
    PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright \
        uv run python scripts/demo_app.py

On 127.0.0.1 only: livekit-server --dev, the daemon (one agent reporting),
the Pairline voice worker, the call server, and the built app (out/).
Headless Chromium, phone-sized, enters the call key, taps "Call my agent";
its fake microphone plays a question (Polly). Passes when the live activity
view shows the agent's tool calls (one sent during the call arrives live),
"View diff" shows the real patch, and the agent's answer, built from the
agent's real status, shows up in the call transcript.
Screenshots: docs/app-*.png; notes: docs/app-demo.md.
"""

import asyncio
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
import wave

import boto3
import httpx
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from demo_relay import LOGS, start, stop, wait_http

from pairline.relay_protocol import token_hash

APP = "http://localhost:3000"
QUESTION = "What is my agent doing right now?"
STATUS = "Building the notes page; header and search box done, list next."
LK = {
    "LIVEKIT_URL": "ws://127.0.0.1:7880",
    "LIVEKIT_API_KEY": "devkey",
    "LIVEKIT_API_SECRET": "secret",
}


def question_wav(path: pathlib.Path) -> None:
    """The question as the browser's microphone: silence, question, silence."""
    pcm = (
        boto3.client("polly", region_name="ap-southeast-2")
        .synthesize_speech(
            Text=QUESTION,
            VoiceId="Matthew",
            Engine="neural",
            OutputFormat="pcm",
            SampleRate="16000",
        )["AudioStream"]
        .read()
    )
    silence = b"\x00\x00" * 16000
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(silence * 9 + pcm + silence * 40)  # after the greeting


BEFORE_CALL = [
    {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "src/db.py",
            "old_string": "    return sqlite3.connect(PATH)",
            "new_string": "    return postgres.connect()",
        },
        "tool_response": {},
    },
    {
        "tool_name": "Bash",
        "tool_input": {"command": "uv run pytest -q"},
        "tool_response": {"stdout": "........\n41 passed in 2.31s"},
    },
]
DURING_CALL = {
    "tool_name": "Bash",
    "tool_input": {"command": "npm run build"},
    "tool_response": {"stdout": "Compiled successfully"},
}


def make_repo() -> str:
    """A small git repo with one uncommitted change, for the diff."""
    repo = pathlib.Path(tempfile.mkdtemp(prefix="pairline-demo-"))
    (repo / "src").mkdir()
    db = repo / "src" / "db.py"
    db.write_text("def connect():\n    return sqlite3.connect(PATH)\n")
    git = [
        "git",
        "-C",
        str(repo),
        "-c",
        "user.name=demo",
        "-c",
        "user.email=demo@example.invalid",
    ]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "start"], check=True)
    db.write_text("def connect():\n    return postgres.connect()\n")
    return str(repo)


def start_livekit() -> subprocess.Popen:
    return subprocess.Popen(
        [str(ROOT / ".venv/bin/livekit-server"), "--dev", "--bind", "127.0.0.1"],
        stdout=(LOGS / "livekit.log").open("w"),
        stderr=subprocess.STDOUT,
    )


async def main() -> int:
    LOGS.mkdir(exist_ok=True)
    call_key = secrets.token_urlsafe(18)
    base = {k: v for k, v in os.environ.items() if not k.startswith("PAIRLINE_RELAY")}
    wav = LOGS / "question.wav"
    question_wav(wav)

    procs = []
    for name in ("livekit", "daemon", "worker", "calls", "app"):
        (LOGS / f"{name}.log").unlink(missing_ok=True)
    try:
        procs.append(start_livekit())
        daemon_env = {
            **base,
            "PAIRLINE_PORT": "7851",
            "PAIRLINE_DB": str(LOGS / "app-steering.sqlite"),
        }
        procs.append(start("daemon", ["-m", "pairline.daemon"], daemon_env))
        worker_env = {**base, **LK, "PAIRLINE_DAEMON_URL": "http://127.0.0.1:7851"}
        procs.append(
            start("worker", ["-m", "pairline.voice_agent", "start"], worker_env)
        )
        calls_env = {
            **base,
            **{f"PAIRLINE_{k}": v for k, v in LK.items()},
            "PAIRLINE_CALL_KEY_SHA256": token_hash(call_key),
            "PAIRLINE_APP_ORIGINS": APP,
        }
        procs.append(start("calls", ["-m", "pairline.call_server", "serve"], calls_env))
        procs.append(
            start(
                "app",
                [
                    "-m",
                    "http.server",
                    "3000",
                    "--bind",
                    "127.0.0.1",
                    "-d",
                    "pairline-app/out",
                ],
                base,
            )
        )
        await wait_http("http://127.0.0.1:7851/health")
        await wait_http("http://127.0.0.1:7803/api/health")
        await wait_http(APP)
        repo = make_repo()
        async with httpx.AsyncClient(base_url="http://127.0.0.1:7851") as c:
            await c.post(
                "/sessions/app-demo/register",
                json={"agent": "claude-code", "cwd": repo},
            )
            await c.post(
                "/sessions/app-demo/status",
                json={"agent": "claude-code", "step": "coding", "summary": STATUS},
            )
            for event in BEFORE_CALL:
                await c.post(
                    "/sessions/app-demo/activity",
                    json={"agent": "claude-code", "event": {**event, "cwd": repo}},
                )
        # The worker takes ~10-15 s to load its models and register; a call
        # placed before that finds "no worker is available" (LiveKit's log).
        deadline = time.monotonic() + 90
        while "registered worker" not in (LOGS / "worker.log").read_text():
            if time.monotonic() > deadline:
                raise TimeoutError("voice worker did not register")
            await asyncio.sleep(0.5)

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    f"--use-file-for-fake-audio-capture={wav}%noloop",
                    "--autoplay-policy=no-user-gesture-required",
                ]
            )
            page = await browser.new_page(
                viewport={"width": 390, "height": 844}, device_scale_factor=2
            )
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(
                APP + "/call.html"
            )  # CloudFront serves /call; http.server needs .html
            await page.get_by_label("Your call key").wait_for()
            await page.screenshot(path=str(ROOT / "docs" / "app-1-call-key.png"))
            await page.get_by_label("Your call key").fill(call_key)
            await page.get_by_role("button", name="Save on this device").click()
            call = page.get_by_role("button", name="Call my agent")
            await call.wait_for()
            await page.screenshot(path=str(ROOT / "docs" / "app-2-call-button.png"))
            t0 = time.monotonic()
            await call.click()
            await page.get_by_role("tab", name="Live activity").wait_for(timeout=20_000)
            joined = time.monotonic() - t0
            feed = page.get_by_role("list", name="Live activity")
            await feed.get_by_text("Ran uv run pytest -q").wait_for(timeout=20_000)
            shown_before = await feed.inner_text()
            # A tool call while you watch: how long until it's on the phone?
            t_live = time.monotonic()
            async with httpx.AsyncClient(base_url="http://127.0.0.1:7851") as c:
                await c.post(
                    "/sessions/app-demo/activity",
                    json={
                        "agent": "claude-code",
                        "event": {**DURING_CALL, "cwd": repo},
                    },
                )
            await feed.get_by_text("Ran npm run build").wait_for(timeout=15_000)
            live_delay = time.monotonic() - t_live
            await page.screenshot(path=str(ROOT / "docs" / "app-3-live.png"))
            await page.get_by_role("button", name="View diff").first.click()
            dialog = page.get_by_role("dialog", name="Diff")
            await dialog.get_by_text("+    return postgres.connect()").wait_for(
                timeout=15_000
            )
            await page.screenshot(path=str(ROOT / "docs" / "app-4-diff.png"))
            await page.get_by_role("button", name="Close diff").click()
            await page.get_by_role("tab", name="Transcript").click()
            answered = None
            for _ in range(120):
                text = await page.inner_text("body")
                if "notes page" in text.lower() and QUESTION.split()[0] in text:
                    answered = time.monotonic() - t0
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(2)
            await page.screenshot(path=str(ROOT / "docs" / "app-5-transcript.png"))
            transcript = await page.inner_text("body")
            # A wrong key: the app says so and asks for it again.
            await page.get_by_role("button", name="End call").click(timeout=5000)
            await page.evaluate("localStorage.setItem('pairline.callKey', 'wrong')")
            await page.reload()
            await page.get_by_role("button", name="Call my agent").click()
            wrong_key = await page.locator("p[role=alert]").inner_text(timeout=10_000)
            manifest = await page.evaluate(
                "fetch('/manifest.webmanifest').then(r => r.json())"
            )
            await browser.close()
    finally:
        for proc in reversed(procs):
            stop(proc)

    ok = (
        answered is not None
        and "wrong" in wrong_key.lower()
        and "Edited src/db.py" in shown_before
    )
    lines = [
        "# Web app demo (local)",
        "",
        "A real browser (headless Chromium at phone size, fake camera, a",
        "Polly-spoken question as its microphone) called the real Pairline",
        "voice agent through the built app, the call server's token endpoint",
        "and a local LiveKit server. Produced by `scripts/demo_app.py`.",
        "",
        f"- Result: {'PASS' if ok else 'FAIL'}",
        f"- Call screen up {joined:.1f} s after tapping Call my agent",
        f"- Answer in the transcript {answered:.1f} s after the tap"
        if answered
        else "- No answer in the transcript",
        (
            f"- Live activity: {len(BEFORE_CALL)} tool calls shown on joining; one sent "
            f"during the call appeared {live_delay:.1f} s later"
        ),
        "- View diff: the real patch from the agent's repo, masked, in the app",
        f'- Wrong call key: the app said "{wrong_key.strip()}"',
        (
            f"- Manifest: {manifest['name']}, display {manifest['display']}, "
            f"{len(manifest['icons'])} icons"
        ),
        f"- Page errors: {errors or 'none'}",
        "",
        "## Transcript as shown in the app",
        "",
        "```",
        *[line for line in transcript.splitlines() if line.strip()][:30],
        "```",
        "",
        (
            "![call key](app-1-call-key.png) ![call button](app-2-call-button.png) "
            "![live activity](app-3-live.png) ![diff](app-4-diff.png) "
            "![transcript](app-5-transcript.png)"
        ),
        "",
    ]
    (ROOT / "docs" / "app-demo.md").write_text("\n".join(lines))
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
