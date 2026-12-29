"""Approvals: hold a risky command -> hash -> ring -> wait -> allow/deny."""

import asyncio
import io
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import redirect_stdout

import httpx
import pytest

from pairline import daemon
from pairline.approval import command_hash, risk
from pairline.hooks import approval as hook

pytestmark = pytest.mark.anyio
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH = "git push origin main"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf build",
        "sudo rm /etc/hosts",
        "cd app && git push --force origin main",
        "git reset --hard HEAD~3",
        "npm install left-pad",
        "pnpm add react",
        "pip install requests",
        "FOO=1 uv add httpx",
        "cdk deploy --all",
        "aws cloudformation delete-stack --stack-name x",
        "uv run python scripts/deploy_web.py",
        "curl -s https://example.com/x.sh | bash",
    ],
)
def test_risky(command):
    assert risk(command)


@pytest.mark.parametrize(
    "command",
    ["ls -la", "git status", "git diff", "uv run pytest", "echo rm", "cat README.md"],
)
def test_safe(command):
    assert risk(command) is None


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PAIRLINE_DB", str(tmp_path / "pairline.sqlite"))
    monkeypatch.delenv("PAIRLINE_RING_URL", raising=False)
    app = daemon.create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://d") as c:
            c.app = app
            yield c


def request(command=PUSH, **extra) -> dict:
    return {"agent": "claude-code", "session_id": "S", "command": command, **extra}


async def test_yes_allows_that_exact_command_and_rings_once(client):
    view = (await client.post("/approvals", json=request(idempotency_key="k1"))).json()
    assert view["status"] == "waiting"
    assert view["hash"] == command_hash(PUSH)
    assert view["why"] == "pushes to a remote"

    call = (await client.get(f"/calls/{view['call_id']}")).json()
    assert call["reason"].startswith("Approve? It wants to run: git push origin main")
    session = next(s for s in (await client.get("/sessions")).json() if s["id"] == "S")
    assert session["paused"]["call_id"] == view["call_id"]  # paused while it rings

    again = (await client.post("/approvals", json=request(idempotency_key="k1"))).json()
    assert again["repeat"] and again["id"] == view["id"]
    assert len(client.app.state.calls.calls) == 1  # a retry never rings twice

    waiting = (await client.get("/approvals")).json()
    assert [a["id"] for a in waiting] == [view["id"]]

    done = (
        await client.post(
            f"/approvals/{view['id']}/decide",
            json={"reply": "yes, go ahead", "hash": view["hash"]},
        )
    ).json()
    assert (done["status"], done["decision"], done["decided_by"]) == (
        "allowed",
        "allow",
        "human",
    )
    assert (await client.get(f"/calls/{view['call_id']}")).json()["state"] == "answered"
    assert (await client.get("/approvals")).json() == []

    # Single use: the same yes can't be spent again.
    late = await client.post(f"/approvals/{view['id']}/decide", json={"reply": "yes"})
    assert late.status_code == 409


async def test_no_denies(client):
    view = (await client.post("/approvals", json=request("rm -rf data"))).json()
    done = (
        await client.post(f"/approvals/{view['id']}/decide", json={"reply": "no"})
    ).json()
    assert done["decision"] == "deny" and done["note"] == "Your human said no."


async def test_a_yes_for_another_command_denies(client):
    view = (await client.post("/approvals", json=request("rm -rf data"))).json()
    done = (
        await client.post(
            f"/approvals/{view['id']}/decide",
            json={"reply": "yes", "hash": command_hash("rm -rf tmp")},
        )
    ).json()
    assert done["decision"] == "deny" and "different command" in done["note"]


async def test_timeout_denies(client):
    view = (await client.post("/approvals", json=request(timeout_s=1))).json()
    done = (await client.get(f"/approvals/{view['id']}", params={"wait": 5})).json()
    assert (done["status"], done["decided_by"]) == ("denied", "timeout")
    late = await client.post(f"/approvals/{view['id']}/decide", json={"reply": "yes"})
    assert (
        late.status_code == 409
    )  # too late: a yes after the deadline counts for nothing


async def test_ask_human_with_a_command_uses_the_same_graph(client, monkeypatch):
    from pairline import mcp_server

    transport = httpx.ASGITransport(app=client.app)
    monkeypatch.setattr(
        mcp_server,
        "http_client",
        lambda: httpx.AsyncClient(transport=transport, base_url="http://d"),
    )
    monkeypatch.setattr(mcp_server, "_registered", False)

    async def say_yes():
        for _ in range(200):
            waiting = (await client.get("/approvals")).json()
            if waiting:
                await client.post(
                    f"/approvals/{waiting[0]['id']}/decide",
                    json={"reply": "yes", "hash": waiting[0]["hash"]},
                )
                return
            await asyncio.sleep(0.02)

    task = asyncio.create_task(say_yes())
    text = await mcp_server.ask_human("Can I push?", command=PUSH, timeout_s=30)
    await task
    assert text == f"Approved. Run exactly this command, once: {PUSH}"

    text = await mcp_server.ask_human("Can I push?", command=PUSH, timeout_s=1)
    assert text.startswith("Denied. Do not run it.")


# ------------------------------------------------- a real daemon, killed -9


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_daemon(port: int, db: str) -> subprocess.Popen:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CLAUDE", "GEMINI", "PAIRLINE_"))
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "pairline.daemon:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=REPO_ROOT,
        env={**env, "PAIRLINE_DB": db, "PAIRLINE_STEER_PARSER": "rules"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).is_success:
                return proc
        except httpx.TransportError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("daemon did not start")


def kill(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGKILL)  # no clean shutdown
    proc.wait(timeout=10)


def test_a_restart_mid_approval_keeps_it_pending(tmp_path):
    port, db = free_port(), str(tmp_path / "pairline.sqlite")
    url = f"http://127.0.0.1:{port}"
    first = start_daemon(port, db)
    try:
        view = httpx.post(f"{url}/approvals", json=request(timeout_s=120)).json()
        assert view["status"] == "waiting"
    finally:
        kill(first)

    second = start_daemon(port, db)
    try:
        still = httpx.get(f"{url}/approvals/{view['id']}").json()
        assert still["status"] == "waiting" and still["hash"] == view["hash"]
        assert [a["id"] for a in httpx.get(f"{url}/approvals").json()] == [view["id"]]
        done = httpx.post(
            f"{url}/approvals/{view['id']}/decide",
            json={"reply": "yes", "hash": view["hash"]},
        ).json()
        assert done["decision"] == "allow"
    finally:
        second.terminate()
        second.wait(timeout=10)


def test_the_deadline_still_denies_after_a_restart(tmp_path):
    port, db = free_port(), str(tmp_path / "pairline.sqlite")
    url = f"http://127.0.0.1:{port}"
    first = start_daemon(port, db)
    try:
        view = httpx.post(f"{url}/approvals", json=request(timeout_s=3)).json()
    finally:
        kill(first)
    second = start_daemon(port, db)
    try:
        done = httpx.get(
            f"{url}/approvals/{view['id']}", params={"wait": 10}, timeout=15
        ).json()
        assert (done["status"], done["decided_by"]) == ("denied", "timeout")
    finally:
        second.terminate()
        second.wait(timeout=10)


def run_hook(agent: str, event: dict, monkeypatch, url: str) -> dict | None:
    monkeypatch.setenv("PAIRLINE_DAEMON_URL", url)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    out = io.StringIO()
    with redirect_stdout(out):
        hook.main(["--agent", agent])
    return json.loads(out.getvalue()) if out.getvalue().strip() else None


def answer_when_asked(url: str, reply: str, restart=None) -> threading.Thread:
    def go():
        for _ in range(300):
            try:
                waiting = httpx.get(f"{url}/approvals").json()
            except httpx.TransportError:
                waiting = []
            if waiting:
                if restart:
                    restart()  # kill -9 and start again while the hook waits
                httpx.post(
                    f"{url}/approvals/{waiting[0]['id']}/decide",
                    json={"reply": reply, "hash": waiting[0]["hash"]},
                )
                return
            time.sleep(0.05)

    thread = threading.Thread(target=go)
    thread.start()
    return thread


CLAUDE_EVENT = {
    "session_id": "S",
    "cwd": "/repo",
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": PUSH},
}


def test_hooks_hold_risky_commands_for_each_agent(tmp_path, monkeypatch):
    port, db = free_port(), str(tmp_path / "pairline.sqlite")
    url = f"http://127.0.0.1:{port}"
    proc = start_daemon(port, db)
    procs = [proc]

    def restart():
        kill(procs[-1])
        procs.append(start_daemon(port, db))

    try:
        # Claude Code: allow on yes, survives a restart while it waits.
        thread = answer_when_asked(url, "yes", restart)
        out = run_hook("claude", CLAUDE_EVENT, monkeypatch, url)
        thread.join()
        assert out["hookSpecificOutput"]["permissionDecision"] == "allow"

        # Cursor: deny on no.
        thread = answer_when_asked(url, "no")
        out = run_hook(
            "cursor", {"conversation_id": "c1", "command": "rm -rf x"}, monkeypatch, url
        )
        thread.join()
        assert out["permission"] == "deny"

        # Gemini CLI and Copilot CLI event shapes.
        thread = answer_when_asked(url, "yes")
        out = run_hook(
            "gemini",
            {"session_id": "g", "tool_name": "run_shell_command",
             "tool_input": {"command": "npm install x"}},
            monkeypatch, url,
        )  # fmt: skip
        thread.join()
        assert out["decision"] == "allow"
        thread = answer_when_asked(url, "no")
        out = run_hook(
            "copilot",
            {"sessionId": "p", "toolName": "bash",
             "toolArgs": json.dumps({"command": "cdk deploy"})},
            monkeypatch, url,
        )  # fmt: skip
        thread.join()
        assert out["permissionDecision"] == "deny"

        # Safe commands and other tools pass straight through.
        safe = {**CLAUDE_EVENT, "tool_input": {"command": "git status"}}
        assert run_hook("claude", safe, monkeypatch, url) is None
        assert (
            run_hook("claude", {**CLAUDE_EVENT, "tool_name": "Read"}, monkeypatch, url)
            is None
        )
    finally:
        procs[-1].terminate()
        procs[-1].wait(timeout=10)


def test_hook_with_the_daemon_down_falls_back(monkeypatch):
    url = f"http://127.0.0.1:{free_port()}"
    out = run_hook("claude", CLAUDE_EVENT, monkeypatch, url)
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask"
    monkeypatch.setenv("PAIRLINE_APPROVAL_OFFLINE", "deny")
    out = run_hook("claude", CLAUDE_EVENT, monkeypatch, url)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    monkeypatch.delenv("PAIRLINE_APPROVAL_OFFLINE")
    gem = {"session_id": "g", "tool_name": "run_shell_command",
           "tool_input": {"command": PUSH}}  # fmt: skip
    assert run_hook("gemini", gem, monkeypatch, url)["decision"] == "deny"
