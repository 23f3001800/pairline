"""Pairline MCP server: lets coding agents report progress and reach a human.

Built on the official MCP Python SDK (package `mcp`, v2: `MCPServer`, which was
called FastMCP in v1). Transport: stdio.

stdio rule: the client and this server exchange protocol messages over stdin
and stdout. So this file must never print() to stdout or read input() from
stdin. Logs go to stderr; a human's answer comes through a file "inbox".

Tools:
  report_status(summary, step)               record a progress update
  ask_human(question, options, timeout_s)    ask a person, wait for the answer
  call_human(reason, urgency)                ask for a person (only logged now)

The inbox is a folder (default: .pairline/ in the repo; override with
PAIRLINE_INBOX). A human answers questions in a second terminal:

  uv run python -m servers.answer_human

Run the server (normally a client such as Claude Code starts it for you):

  uv run python -m servers.pairline_mcp
"""

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer

logging.basicConfig(
    stream=sys.stderr,  # never stdout: stdout carries the MCP protocol
    level=logging.INFO,
    format="%(asctime)s pairline %(levelname)s %(message)s",
)
logger = logging.getLogger("pairline")

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_TIMEOUT_S = 600  # an agent may not block on a human for more than 10 min
POLL_INTERVAL_S = 0.25

mcp = MCPServer("pairline")


def inbox() -> Path:
    """The folder shared with the human's answer_human terminal."""
    return Path(os.getenv("PAIRLINE_INBOX", REPO_ROOT / ".pairline"))


def questions_dir() -> Path:
    return inbox() / "questions"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _append_jsonl(name: str, record: dict) -> None:
    path = inbox() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def write_json_atomically(path: Path, data: dict) -> None:
    """Write to a temp file, then rename: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


@mcp.tool()
def report_status(summary: str, step: str) -> str:
    """Report your progress to the human supervising this work.

    Call it when you start a task, at each milestone and when you finish.
    `step` is a short label such as "planning", "tests" or "done"; `summary`
    is one or two sentences on what you did and what comes next.
    """
    summary, step = summary.strip(), step.strip()
    if not summary:
        raise ValueError("summary must not be empty")
    if not step:
        raise ValueError("step must not be empty")
    _append_jsonl("status.jsonl", {"time": _now(), "step": step, "summary": summary})
    logger.info("status [%s] %s", step, summary)
    return f"Status recorded: [{step}] {summary}"


@mcp.tool()
async def ask_human(question: str, options: list[str], timeout_s: int = 120) -> str:
    """Ask the human a multiple-choice question and wait for the answer.

    Use it only for decisions you can't make safely yourself (for example
    deleting data or choosing between designs). Give 2 or more short options.
    If nobody answers within timeout_s seconds, you get a "no answer" result:
    then choose the safest option or stop.
    """
    question = question.strip()
    options = [o.strip() for o in options if o.strip()]
    if not question:
        raise ValueError("question must not be empty")
    if len(options) < 2:
        raise ValueError("give at least 2 options")
    if len(set(options)) != len(options):
        raise ValueError("options must be different from each other")
    if not 1 <= timeout_s <= MAX_TIMEOUT_S:
        raise ValueError(f"timeout_s must be between 1 and {MAX_TIMEOUT_S}")

    qid = uuid.uuid4().hex[:8]
    question_path = questions_dir() / f"{qid}.json"
    answer_path = questions_dir() / f"{qid}.answer.json"
    write_json_atomically(
        question_path,
        {
            "id": qid,
            "time": _now(),
            "question": question,
            "options": options,
            "timeout_s": timeout_s,
        },
    )
    logger.info("question %s waiting for a human: %s %s", qid, question, options)

    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline:
            if answer_path.exists():
                choice = json.loads(answer_path.read_text(encoding="utf-8"))["choice"]
                if choice not in options:  # never trust a file blindly
                    raise ValueError(f"answer {choice!r} is not one of the options")
                logger.info("question %s answered: %s", qid, choice)
                return f"The human chose: {choice}"
            # Sleeping with asyncio (not time.sleep) keeps the server responsive.
            await asyncio.sleep(POLL_INTERVAL_S)
        logger.warning("question %s timed out after %s s", qid, timeout_s)
        return (
            f"No answer within {timeout_s} seconds. "
            "Choose the safest option, or stop and call call_human."
        )
    finally:
        # Runs on answer, timeout or cancellation: no stale questions left over.
        question_path.unlink(missing_ok=True)
        answer_path.unlink(missing_ok=True)


@mcp.tool()
def call_human(
    reason: str, urgency: Literal["low", "normal", "high"] = "normal"
) -> str:
    """Ask for a person to step in: you're blocked, or something looks risky.

    For now this only records the request; nobody is paged.
    """
    reason = reason.strip()
    if not reason:
        raise ValueError("reason must not be empty")
    _append_jsonl("calls.jsonl", {"time": _now(), "urgency": urgency, "reason": reason})
    logger.warning("HUMAN NEEDED (%s): %s", urgency, reason)
    return f"Logged a {urgency}-urgency request for a human. Nobody is paged yet."


if __name__ == "__main__":
    mcp.run()  # stdio by default
