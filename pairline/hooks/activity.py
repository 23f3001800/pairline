"""Hook for any coding agent: add each finished tool call to the live feed.

The agent runs this after a tool call, with the event as JSON on stdin. It
sends the event to the daemon, which turns it into one short, masked line of
the live activity feed you watch on a call (pairline/activity.py).

  --agent claude   Claude Code PostToolUse (also hands the agent any new
                   instructions from you, as claude_guidance did)
  --agent gemini   Gemini CLI AfterTool
  --agent cursor   Cursor afterShellExecution and afterFileEdit
  --agent copilot  GitHub Copilot CLI postToolUse

It never blocks or breaks the agent: if the daemon is down, it prints
nothing and exits 0. See the README for each agent's settings.
"""

import argparse
import json
import os
import sys

import httpx

from pairline import DEFAULT_DAEMON_URL

NAMES = {"claude": "claude-code"}


def session_of(event: dict) -> str:
    return str(
        event.get("session_id")
        or event.get("conversation_id")
        or event.get("sessionId")
        or "unknown"
    )


def guidance_output(instructions: list) -> dict | None:
    if not instructions:
        return None
    text = "New instructions from your human (follow them):\n" + "\n".join(
        f"- {i}" for i in instructions
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": text,
        }
    }


def send(agent: str, event: dict, daemon: str | None = None) -> dict | None:
    """Post the event; for Claude Code, return its guidance output."""
    daemon = daemon or os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL)
    try:
        reply = httpx.post(
            f"{daemon}/sessions/{session_of(event)}/activity",
            json={
                "agent": NAMES.get(agent, agent),
                "event": event,
                "take_guidance": agent == "claude",
            },
            timeout=2,
        )
        body = reply.json() if reply.is_success else {}
    except (httpx.HTTPError, ValueError):
        return None
    return (
        guidance_output(body.get("instructions") or []) if agent == "claude" else None
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--agent", choices=["claude", "gemini", "cursor", "copilot"], default="claude"
    )
    args = parser.parse_args(argv)
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    out = send(args.agent, event)
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
