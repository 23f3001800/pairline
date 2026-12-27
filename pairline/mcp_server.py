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

import logging
import os
import sys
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


def _with_instructions(text: str, reply: dict) -> str:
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
async def ask_human(question: str, options: list[str], timeout_s: int = 120) -> str:
    """Ask the human a multiple-choice question and wait for the answer.

    Use it only for decisions you can't make safely yourself (for example
    deleting data or choosing between designs). Give 2 to 10 short options.
    If nobody answers within timeout_s seconds (1 to 600), you get a "no
    answer" result: then choose the safest option or stop.
    """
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


@mcp.tool()
async def get_guidance() -> str:
    """Check for new instructions from your human. Call it between steps.

    Your human may change the plan, pause or resume you, or answer a question
    from a phone call. If there is guidance, follow it before going on.
    """
    reply = await _post("guidance", {})
    if not reply.get("instructions"):
        return "No new guidance. Carry on."
    return _with_instructions("Guidance from your human.", reply)


@mcp.tool()
async def call_human(
    reason: str, urgency: Literal["low", "normal", "high"] = "normal"
) -> str:
    """Ask for a person to step in: you're blocked, or something looks risky.

    For now this only records the request; nobody is called yet.
    """
    reply = await _post("call_human", {"reason": reason, "urgency": urgency})
    return _with_instructions(
        f"Logged a {urgency}-urgency request for a human. Nobody is called yet.", reply
    )


if __name__ == "__main__":
    logger.info("agent=%s session=%s", AGENT, SESSION_ID)
    mcp.run()  # stdio by default
