"""Pairline MCP server: the one entry point for any coding agent.

Built on the official MCP Python SDK (package `mcp`, v2: MCPServer, called
FastMCP in v1). Transport: stdio. Each agent starts its own copy, and every
tool call is forwarded to the local daemon (pairline.daemon), which must be
running:

  uv run python -m pairline.daemon

stdio rule: stdin/stdout carry the MCP protocol, so this file never print()s
or reads input(). Logs go to stderr.

Which agent is this? PAIRLINE_AGENT if set (the repo's .mcp.json and
.gemini/settings.json set it), otherwise guessed from the environment.
Session id: Claude Code's own session id when available (so the daemon can
tail its transcript), otherwise a random id for this server's lifetime.

Instructions the human queued for this agent come back with any tool reply
and are appended to the tool's result text.
"""

import asyncio
import logging
import os
import sys
import time
import uuid
from typing import Literal

import httpx
from mcp.server.mcpserver import MCPServer

from pairline import DEFAULT_DAEMON_URL
from pairline.transcript import claude_transcript_path

logging.basicConfig(
    stream=sys.stderr,  # never stdout: stdout carries the MCP protocol
    level=logging.INFO,
    format="%(asctime)s pairline-mcp %(levelname)s %(message)s",
)
logger = logging.getLogger("pairline.mcp")

REQUEST_TIMEOUT_S = 10.0
CALL_WAIT_S = 200.0  # two rings a minute apart, plus margin
DAEMON_DOWN = (
    "The Pairline daemon isn't running. Start it with: uv run python -m pairline.daemon"
)

mcp = MCPServer("pairline")


def detect_agent() -> str:
    if os.getenv("PAIRLINE_AGENT"):
        return os.environ["PAIRLINE_AGENT"]
    if os.getenv("CLAUDECODE"):
        return "claude-code"
    if os.getenv("GEMINI_CLI"):
        return "gemini-cli"
    return "agent"


AGENT = detect_agent()
# Claude Code's id only for Claude Code: other agents started from a Claude
# Code terminal inherit CLAUDE_CODE_SESSION_ID and would merge into its session.
_CLAUDE_ID = os.getenv("CLAUDE_CODE_SESSION_ID") if AGENT == "claude-code" else None
SESSION_ID = _CLAUDE_ID or f"{AGENT}-{uuid.uuid4().hex[:8]}"


def transcript_for_this_agent() -> str | None:
    if os.getenv("PAIRLINE_TRANSCRIPT"):
        return os.environ["PAIRLINE_TRANSCRIPT"]
    if AGENT == "claude-code" and os.getenv("CLAUDE_CODE_SESSION_ID"):
        path = claude_transcript_path(os.getcwd(), os.environ["CLAUDE_CODE_SESSION_ID"])
        return str(path)  # the daemon waits for it if it doesn't exist yet
    return None


def http_client() -> httpx.AsyncClient:
    """Tests replace this with a client wired straight to the daemon app."""
    base_url = os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL)
    return httpx.AsyncClient(base_url=base_url, timeout=REQUEST_TIMEOUT_S)


_registered = False


async def _post(path: str, body: dict, timeout_s: float = REQUEST_TIMEOUT_S) -> dict:
    """POST to the daemon for this session; register first on the first call."""
    global _registered
    async with http_client() as client:
        try:
            if not _registered:
                await _send(
                    client,
                    "register",
                    {
                        "cwd": os.getcwd(),
                        "transcript_path": transcript_for_this_agent(),
                    },
                    REQUEST_TIMEOUT_S,
                )
                _registered = True
            return await _send(client, path, body, timeout_s)
        except httpx.TransportError:
            raise RuntimeError(DAEMON_DOWN) from None


async def _send(
    client: httpx.AsyncClient, path: str, body: dict, timeout_s: float
) -> dict:
    response = await client.post(
        f"/sessions/{SESSION_ID}/{path}",
        json={"agent": AGENT, **body},
        timeout=timeout_s,
    )
    if response.status_code == 422:
        raise ValueError(_validation_message(response))
    response.raise_for_status()
    return response.json()


def _validation_message(response: httpx.Response) -> str:
    try:
        errors = response.json()["detail"]
        return "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in errors)
    except (ValueError, KeyError, TypeError, IndexError):
        return response.text


PAUSED = (
    'You are paused: your human missed a call about "{reason}". Don\'t change '
    "anything. Call get_guidance every few minutes; you can go on once it no "
    "longer says you are paused."
)


def _with_instructions(text: str, reply: dict) -> str:
    paused = reply.get("paused")
    if paused and paused.get("state") == "missed":
        text = f"{text}\n\n{PAUSED.format(reason=paused['reason'])}"
    instructions = reply.get("instructions") or []
    if not instructions:
        return text
    lines = "\n".join(f"- {i}" for i in instructions)
    return f"{text}\n\nNew instructions from your human (follow them):\n{lines}"


@mcp.tool()
async def report_status(summary: str, step: str) -> str:
    """Report your progress to the human supervising this work.

    Call it when you start a task, at each milestone and when you finish.
    `step` is a short label such as "planning", "tests" or "done"; `summary`
    is one or two sentences on what you did and what comes next. The reply
    may include new instructions from the human: follow them.
    """
    reply = await _post("status", {"summary": summary, "step": step})
    return _with_instructions(
        f"Status recorded: [{step.strip()}] {summary.strip()}", reply
    )


@mcp.tool()
async def ask_human(
    question: str,
    options: list[str] | None = None,
    timeout_s: int = 120,
    command: str | None = None,
) -> str:
    """Ask the human a multiple-choice question and wait for the answer.

    Use it only for decisions you can't make safely yourself (for example
    deleting data or choosing between designs). Give 2 to 10 short options.
    If nobody answers within timeout_s seconds (1 to 600), you get a "no
    answer" result: then choose the safest option or stop.

    Before a risky shell command (rm, git push, deploys, package installs),
    set `command` to the exact command line instead of giving options: your
    human's phone rings and you get "Approved" or "Denied". Run exactly that
    command only if approved; never run it after "Denied".
    """
    if command:
        return await _approve(question, command, timeout_s)
    if not options:
        return "Give 2 to 10 options, or set command for an approval."
    body = {"question": question, "options": options, "timeout_s": timeout_s}
    # The daemon holds the request open until answered, so wait a bit longer.
    reply = await _post("questions", body, timeout_s=timeout_s + REQUEST_TIMEOUT_S)
    if reply["answered"]:
        text = f"The human chose: {reply['choice']}"
    else:
        text = (
            f"No answer within {timeout_s} seconds. "
            "Choose the safest option, or stop and call call_human."
        )
    return _with_instructions(text, reply)


async def _approve(question: str, command: str, timeout_s: int) -> str:
    """The same approval graph the hooks use (pairline/approval.py)."""
    global _registered
    timeout_s = max(1, min(timeout_s, 3600))
    body = {
        "agent": AGENT,
        "session_id": SESSION_ID,
        "command": command,
        "cwd": os.getcwd(),
        "timeout_s": timeout_s,
        "idempotency_key": uuid.uuid4().hex,
    }
    async with http_client() as client:
        try:
            if not _registered:
                await _send(client, "register", {"cwd": os.getcwd()}, REQUEST_TIMEOUT_S)
                _registered = True
            view = (await client.post("/approvals", json=body)).json()
            give_up = time.monotonic() + timeout_s + 60
            while view.get("status") == "waiting" and time.monotonic() < give_up:
                try:
                    response = await client.get(
                        f"/approvals/{view['id']}",
                        params={"wait": 25},
                        timeout=35,
                    )
                    view = response.json()
                except httpx.TransportError:
                    await asyncio.sleep(1)  # daemon restarting: keep waiting
        except httpx.TransportError:
            return "Denied: " + DAEMON_DOWN
    if view.get("decision") == "allow":
        return f"Approved. Run exactly this command, once: {command}"
    return f"Denied. Do not run it. {view.get('note', '')}".strip()


@mcp.tool()
async def get_guidance() -> str:
    """Check for new instructions from your human. Call it between steps.

    Your human may change the plan, pause or resume you, or answer a question
    from a phone call. If there is guidance, follow it before going on.
    """
    reply = await _post("guidance", {})
    if not reply.get("instructions"):
        if reply.get("paused"):
            return _with_instructions("No new guidance yet.", reply)
        return "No new guidance. Carry on."
    return _with_instructions("Guidance from your human.", reply)


@mcp.tool()
async def call_human(
    reason: str, urgency: Literal["low", "normal", "high"] = "normal"
) -> str:
    """Phone your human: you're blocked, or you need approval for something risky.

    Their phone rings with `reason` (one sentence: what you need and why). This
    waits until they answer or the call is missed (it rings twice, a minute
    apart, so up to about 2 minutes). Don't continue while it rings. If they
    answer, they talk to Pairline's call agent and may send instructions:
    call get_guidance next. If they miss it, you stay paused.
    """
    body = {
        "reason": reason,
        "urgency": urgency,
        "idempotency_key": uuid.uuid4().hex,  # reused by the retry below
    }
    try:
        reply = await _post("call_human", body, timeout_s=CALL_WAIT_S)
    except (RuntimeError, httpx.TimeoutException):
        # Same key: the daemon returns the call it already has, never a new ring.
        reply = await _post("call_human", body, timeout_s=CALL_WAIT_S)
    call = reply["call"]
    if call["state"] == "answered":
        text = (
            "Your human answered the call. They may send instructions now: "
            "call get_guidance, then follow them."
        )
    else:
        text = f"Your human missed the call (it rang {call['rings']} times)."
        if not call["delivered"]:
            text += " No phone is set up to ring, so the call was only logged."
    return _with_instructions(text, reply)


def main() -> None:
    logger.info("agent=%s session=%s", AGENT, SESSION_ID)
    mcp.run()  # stdio by default


if __name__ == "__main__":
    main()
