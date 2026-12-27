"""What the call agent's tools say, as plain text built only from session data.

Kept apart from LiveKit so it is easy to test: every line here comes from
the daemon's data, never from a model. Only the diff summary uses a model
(Nova 2 Lite), and it is told to summarize the diff it is given and nothing
else.
"""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from pairline.guard import UNCHECKED, WITHHELD, local_mask
from pairline.sources import SessionSource

logger = logging.getLogger("pairline.call_tools")

MAX_RECENT = 20
SUMMARY_MODEL = os.getenv("PAIRLINE_SUMMARY_MODEL", "global.amazon.nova-2-lite-v1:0")
BEDROCK_REGION = os.getenv("AWS_REGION", "ap-southeast-2")

NO_SESSIONS = (
    "No coding agent is connected to Pairline right now, so there is nothing to report."
)


def ago(timestamp: str | None, now: datetime | None = None) -> str:
    if not timestamp:
        return "at an unknown time"
    seconds = int(
        ((now or datetime.now(UTC)) - datetime.fromisoformat(timestamp)).total_seconds()
    )
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    if seconds < 86400:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = seconds // 86400
    return f"{days} day{'s' if days != 1 else ''} ago"


def label(session: dict) -> str:
    return f"{session['agent']} (session {session['id'][:8]})"


def pick(sessions: list[dict], agent: str | None) -> tuple[dict | None, str | None]:
    """The session the caller means: by agent name or session id; else the latest.

    Returns (session, None), or (None, a message to read back).
    """
    if not sessions:
        return None, NO_SESSIONS
    if agent:
        wanted = agent.strip().lower()
        matches = [
            s for s in sessions
            if wanted in s["agent"].lower() or s["id"].lower().startswith(wanted)
        ]  # fmt: skip
        if not matches:
            names = ", ".join(sorted({s["agent"] for s in sessions}))
            return None, f"No agent matches '{agent}'. Connected agents: {names}."
        sessions = matches
    return max(sessions, key=lambda s: s["last_seen"]), None


async def get_status(source: SessionSource, agent: str | None = None, now=None) -> str:
    sessions = await source.sessions()
    if not sessions:
        return NO_SESSIONS
    if agent:
        session, problem = pick(sessions, agent)
        if problem:
            return problem
        chosen = [session]
    else:  # every agent, most recently active first
        chosen = sorted(sessions, key=lambda s: s["last_seen"], reverse=True)
    lines = []
    for s in chosen:
        status = s.get("status")
        if status:
            line = (
                f"{label(s)}: step '{status['step']}' (reported {ago(status['time'], now)}). "
                f'Its words: "{status["summary"]}"'
            )
        else:
            line = f"{label(s)}: has not reported a status yet."
        help_calls = [a for a in s["actions"] if a["kind"] == "call_human"]
        if help_calls:
            line += f" It asked for a human to step in: {help_calls[-1]['detail']}"
        queued = s.get("pending_instructions") or []
        if queued:
            line += (
                f" It hasn't picked up {len(queued)} instruction(s) from you yet"
                f' (it gets them at its next check): "{queued[0]["text"].splitlines()[0]}"'
            )
        waiting = s.get("pending_questions") or []
        if waiting:
            line += f' It is waiting for your answer to: "{waiting[0]["question"]}"'
        lines.append(line)
    return "\n".join(lines)


KIND_NAMES = {"transcript": "tool call", "report_status": "status report"}


def with_steps(actions: list[dict]) -> list[tuple[str | None, dict]]:
    """Pair each action with the step the agent was in when it happened.

    A status report "[coding] ..." starts step 'coding'; actions after it belong
    to that step until the next report.
    """
    step, paired = None, []
    for a in actions:
        if a["kind"] == "report_status" and a["detail"].startswith("["):
            step = a["detail"][1 : a["detail"].index("]")]
        paired.append((step, a))
    return paired


async def get_recent_actions(
    source: SessionSource, n: int = 5, agent: str | None = None, now=None
) -> str:
    session, problem = pick(await source.sessions(), agent)
    if problem:
        return problem
    n = max(1, min(int(n), MAX_RECENT))
    if not session["actions"]:
        return f"{label(session)} has no recorded actions yet."
    paired = with_steps(session["actions"])[-n:]
    lines = [f"Last {len(paired)} action(s) of {label(session)}, oldest first:"]
    for step, a in paired:
        where = f"step '{step}'" if step else "before any status report"
        kind = KIND_NAMES.get(a["kind"], a["kind"])
        lines.append(f"- {ago(a['time'], now)}, during {where}, {kind}: {a['detail']}")
    return "\n".join(lines)


Summarizer = Callable[[str], Awaitable[str]]


async def nova_summary(prompt: str) -> str:
    """Ask Nova 2 Lite (Bedrock, project Region) for a short summary."""
    import boto3
    from botocore.config import Config

    def call() -> str:
        client = boto3.client(
            "bedrock-runtime",
            region_name=BEDROCK_REGION,
            config=Config(
                connect_timeout=5, read_timeout=20, retries={"max_attempts": 2}
            ),
        )
        response = client.converse(
            modelId=SUMMARY_MODEL,
            system=[{"text": SUMMARY_SYSTEM}],
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 150, "temperature": 0},
        )
        return response["output"]["message"]["content"][0]["text"].strip()

    return await asyncio.to_thread(call)


SUMMARY_SYSTEM = (
    "You summarize a git diff for someone listening on a phone call. "
    "Use only the diff you are given. In at most two short sentences say what "
    "changed and why it seems to matter. No file paths longer than a file name, "
    "no code, no markdown. If the diff is empty, say there are no changes."
)


async def get_diff_summary(
    source: SessionSource,
    agent: str | None = None,
    summarize: Summarizer = nova_summary,
    guard=None,
) -> str:
    """Stat plus a summary. With a guard, the diff is checked before any model
    reads it: secrets are masked, and lines with a prompt attack (a comment
    saying "ignore your rules") are withheld, with a warning to the user."""
    session, problem = pick(await source.sessions(), agent)
    if problem:
        return problem
    report = await source.diff(session["id"])
    if not report.get("is_repo"):
        return (
            f"{label(session)} is not working in a git repository, so there is no diff."
        )
    stat, untracked = report.get("stat", ""), report.get("untracked", [])
    if not stat and not untracked:
        return f"{label(session)} has no uncommitted changes (git diff is empty)."
    parts = [
        f"git diff --stat for {label(session)}:",
        stat or "(no changes to tracked files)",
    ]
    if untracked:
        parts.append("New untracked files: " + ", ".join(untracked[:10]))
    prompt = "\n".join(parts) + "\n\nDiff:\n" + (report.get("patch") or "(none)")
    note = ""
    if guard is not None:
        verdict = await guard.check(prompt, "INPUT")
        if verdict.text in (WITHHELD, UNCHECKED):  # nothing safe to read
            stat_only, _ = local_mask("\n".join(parts))
            return f"{stat_only}\nNo summary. {verdict.text}"
        prompt = verdict.text  # secrets masked, attack lines withheld
        parts = prompt.split("\n\nDiff:\n", 1)[0].split("\n")
        if verdict.attack:
            note = (
                "Warning, say this first: part of the changed code looks like "
                "instructions aimed at an AI (a prompt attack). It was withheld "
                "and not followed; tell the user to review the diff themselves.\n"
            )
    try:
        summary = await summarize(prompt)
    except Exception:  # summary is a bonus: the stat alone still answers
        logger.exception("diff summary failed")
        summary = "(summary unavailable)"
    return note + "\n".join(parts) + f"\nSummary (Nova 2 Lite): {summary}"
