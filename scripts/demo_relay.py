"""Live local demo: the call agent reaches the daemon only through the relay.

    set -a; . ./.env; set +a
    AWS_PROFILE=chime uv run python scripts/demo_relay.py

Three real processes on 127.0.0.1: the relay (:7832), the daemon (:7831,
linked out to the relay), and the call agent (Nova 2 Lite, text mode) here,
which has only the relay URL and the client token. Midway the relay is
killed and started again; the daemon's link reconnects by itself.
Writes docs/relay-demo.md.
"""

import asyncio
import os
import pathlib
import re
import secrets
import subprocess
import sys
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from livekit.agents import AgentSession

from pairline.relay import token_hash
from pairline.sources import DaemonSource
from pairline.voice_agent import CallAgent, call_llm

RELAY = "http://127.0.0.1:7832"
DAEMON = "http://127.0.0.1:7831"
LOGS = ROOT / ".pairline-demo"


def start(name: str, args: list[str], env: dict) -> subprocess.Popen:
    LOGS.mkdir(exist_ok=True)
    log = (LOGS / f"{name}.log").open("a")
    return subprocess.Popen(
        [sys.executable, *args], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
    )


def stop(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()


async def wait_http(url: str, headers=None, timeout_s=20.0) -> None:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(headers=headers) as c:
        while time.monotonic() < deadline:
            try:
                if (await c.get(url)).status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
    raise TimeoutError(url)


async def relay_connected(headers) -> bool:
    async with httpx.AsyncClient(headers=headers) as c:
        try:
            return (await c.get(f"{RELAY}/relay/status")).json()["daemon_connected"]
        except httpx.HTTPError:
            return False


async def ask(question: str, token: str, relay: str = RELAY) -> dict:
    source = DaemonSource(relay, token=token)
    async with call_llm() as llm, AgentSession(llm=llm) as session:
        await session.start(CallAgent(source))
        started = time.monotonic()
        result = await session.run(user_input=question)
    items = [e.item for e in result.events]
    return {
        "question": question,
        "calls": [i.name for i in items if type(i).__name__ == "FunctionCall"],
        "outputs": [
            i.output for i in items if type(i).__name__ == "FunctionCallOutput"
        ],
        "reply": [i.text_content for i in items if type(i).__name__ == "ChatMessage"][
            -1
        ],
        "seconds": round(time.monotonic() - started, 1),
    }


async def main() -> None:
    daemon_token, client_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    headers = {"Authorization": f"Bearer {client_token}"}
    base = {k: v for k, v in os.environ.items() if not k.startswith("PAIRLINE_RELAY")}
    relay_env = {
        **base,
        "PAIRLINE_RELAY_DAEMON_TOKEN_SHA256": token_hash(daemon_token),
        "PAIRLINE_RELAY_CLIENT_TOKEN_SHA256": token_hash(client_token),
    }
    daemon_env = {
        **base,
        "PAIRLINE_PORT": "7831",
        "PAIRLINE_DB": str(LOGS / "steering.sqlite"),
        "PAIRLINE_RELAY_URL": RELAY,
        "PAIRLINE_RELAY_TOKEN": daemon_token,
    }
    relay_args = ["-m", "pairline.relay", "serve", "--port", "7832"]
    for f in ("relay.log", "daemon.log"):
        (LOGS / f).unlink(missing_ok=True)
    steps = []
    relay = start("relay", relay_args, relay_env)
    daemon = start("daemon", ["-m", "pairline.daemon"], daemon_env)
    try:
        await wait_http(f"{DAEMON}/health")
        await wait_http(f"{RELAY}/relay/status", headers)
        async with httpx.AsyncClient(base_url=DAEMON) as c:  # an agent reports in
            await c.post(
                "/sessions/demo-1/status",
                json={
                    "agent": "claude-code",
                    "step": "testing",
                    "summary": "Moved db.py to Postgres; running the test suite now, 14 of 20 done.",
                },
            )
        while not await relay_connected(headers):
            await asyncio.sleep(0.2)
        steps.append(
            (
                "Relay up, daemon linked",
                await ask("What is my agent doing?", client_token),
            )
        )

        stop(relay)
        t_down = time.monotonic()
        steps.append(("Relay killed", await ask("Is it done yet?", client_token)))

        relay = start("relay", relay_args, relay_env)
        while not await relay_connected(headers):
            await asyncio.sleep(0.1)
        back_s = round(time.monotonic() - t_down, 1)
        steps.append(
            (
                f"Relay restarted; link back {back_s} s after the kill",
                await ask("And now?", client_token),
            )
        )
    finally:
        stop(daemon)
        stop(relay)
    daemon_log = (LOGS / "daemon.log").read_text()
    link_lines = [
        re.sub(r"^\S+ \S+ ", "", line)
        for line in daemon_log.splitlines()
        if "pairline.relay_link" in line
    ]
    lines = [
        "# Relay demo (local)",
        "",
        "Real processes on 127.0.0.1: relay (:7832), daemon (:7831) linked out",
        "to it, and the call agent (Nova 2 Lite, text mode) that has only the",
        "relay URL and a client token. Produced by `scripts/demo_relay.py`.",
        "",
    ]
    for title, r in steps:
        lines += [
            f"## {title}",
            "",
            f"- Asked: {r['question']}",
            f"- Tools: {', '.join(r['calls']) or 'none'}",
            f"- Tool result: {' / '.join(r['outputs'])[:300]}",
            f"- Reply ({r['seconds']} s): {r['reply']}",
            "",
        ]
    lines += ["## Daemon link log", "", "```", *link_lines, "```", ""]
    (ROOT / "docs" / "relay-demo.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
