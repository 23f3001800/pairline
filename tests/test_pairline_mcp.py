"""MCP server tests: each tool forwards to the daemon. No real agent or AWS."""

import asyncio
import os
import socket
import subprocess
import sys
import time

import httpx
import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pairline import daemon
from pairline import mcp_server as server

pytestmark = pytest.mark.anyio

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def app(monkeypatch):
    """A daemon app, with the MCP server's HTTP client wired straight to it."""
    app = daemon.create_app()
    monkeypatch.setattr(server, "AGENT", "test-agent")  # not claude-code: no transcript
    monkeypatch.setattr(server, "SESSION_ID", "test-session")
    monkeypatch.setattr(server, "_registered", False)
    monkeypatch.setattr(
        server,
        "http_client",
        lambda: httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://daemon"
        ),
    )
    async with app.router.lifespan_context(app):
        yield app


def session(app) -> dict:
    return app.state.store.sessions["test-session"].view()


async def test_report_status_registers_then_forwards(app):
    reply = await server.report_status("Wrote the daemon", "code")

    assert reply == "Status recorded: [code] Wrote the daemon"
    s = session(app)
    assert s["agent"] == "test-agent" and s["cwd"] == os.getcwd()
    assert s["status"]["summary"] == "Wrote the daemon"


async def test_ask_human_waits_for_the_humans_answer(app):
    store = app.state.store
    ask = asyncio.create_task(server.ask_human("Ship it?", ["yes", "no"], timeout_s=5))
    while not store.pending_questions():
        await asyncio.sleep(0.01)

    store.answer(store.pending_questions()[0].id, "yes")

    assert await ask == "The human chose: yes"


async def test_ask_human_reports_a_timeout(app):
    reply = await server.ask_human("Anyone?", ["yes", "no"], timeout_s=1)
    assert reply.startswith("No answer within 1 seconds")


async def test_queued_instructions_come_back_with_the_next_tool_reply(app):
    await server.report_status("Starting", "plan")
    app.state.store.add_instruction("test-session", "Use SQLite, not DynamoDB")

    task = asyncio.create_task(server.call_human("Need a decision", "low"))
    calls = app.state.calls
    for _ in range(500):  # a broken call_human must fail, not hang
        if calls.calls:
            break
        await asyncio.sleep(0.01)
    calls.answer(next(iter(calls.calls)))
    reply = await task

    assert reply.startswith("Your human answered the call.")
    assert "New instructions from your human" in reply
    assert "- Use SQLite, not DynamoDB" in reply


async def test_a_missed_call_pauses_the_agent(app):
    app.state.calls.ring_again_after_s = app.state.calls.give_up_after_s = 0.05
    reply = await server.call_human("Approve deleting the old bucket?", "high")
    assert reply.startswith("Your human missed the call (it rang 2 times).")
    assert "No phone is set up" in reply
    assert "You are paused" in reply

    guidance = await server.get_guidance()
    assert guidance.startswith("No new guidance yet.") and "You are paused" in guidance


async def test_daemon_validation_errors_become_tool_errors(app):
    with pytest.raises(ValueError, match="options"):
        await server.ask_human("Pick", ["only one"], timeout_s=5)


async def test_a_stopped_daemon_gives_a_clear_error(monkeypatch):
    monkeypatch.setattr(server, "_registered", False)
    monkeypatch.setattr(
        server,
        "http_client",
        lambda: httpx.AsyncClient(base_url="http://127.0.0.1:9", timeout=2),
    )
    with pytest.raises(RuntimeError, match="daemon isn't running"):
        await server.report_status("hello", "x")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# The real processes must not inherit this machine's Claude/Gemini session.
CLEAN_ENV = {
    k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "GEMINI"))
}


@pytest.fixture
def daemon_url():
    """Start a real daemon process on a free port (sync fixture: blocking is OK)."""
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "pairline.daemon:app"]
        + ["--host", "127.0.0.1", "--port", str(port)],
        cwd=REPO_ROOT,
        env={
            **CLEAN_ENV,
            "PAIRLINE_DB": os.environ["PAIRLINE_DB"],
            "PAIRLINE_STEER_PARSER": "rules",
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/health", timeout=0.5).is_success:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        else:
            raise RuntimeError("daemon did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def test_two_real_agents_end_to_end_over_stdio(daemon_url):
    """Real daemon + two real MCP server processes (two agents) over stdio."""

    async def agent(name: str) -> str:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "pairline.mcp_server"],
            env={
                **CLEAN_ENV,
                "PAIRLINE_DAEMON_URL": daemon_url,
                "PAIRLINE_AGENT": name,
            },
            cwd=REPO_ROOT,
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as s,
        ):
            await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            assert tools == {"report_status", "ask_human", "call_human", "get_guidance"}
            result = await s.call_tool(
                "report_status", {"summary": f"Hello from {name}", "step": "e2e"}
            )
            return result.content[0].text

    replies = await asyncio.gather(agent("agent-one"), agent("agent-two"))
    async with httpx.AsyncClient(base_url=daemon_url) as client:
        found = (await client.get("/sessions")).json()

    assert all(r.startswith("Status recorded") for r in replies)
    assert sorted(s["agent"] for s in found) == ["agent-one", "agent-two"]
    assert {s["status"]["summary"] for s in found} == {
        "Hello from agent-one",
        "Hello from agent-two",
    }


@pytest.mark.parametrize(
    ("agent", "uses_claude_id"), [("claude-code", True), ("gemini-cli", False)]
)
def test_only_claude_code_uses_claudes_session_id(agent, uses_claude_id):
    """A Gemini CLI started from a Claude Code terminal inherits its session id."""
    env = {**CLEAN_ENV, "CLAUDE_CODE_SESSION_ID": "claude-abc", "PAIRLINE_AGENT": agent}
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "from pairline import mcp_server; print(mcp_server.SESSION_ID)",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert (out == "claude-abc") is uses_claude_id
