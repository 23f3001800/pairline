"""Claude Code hook: hand the agent any new guidance after each tool call.

Claude Code runs this on PostToolUse with the event as JSON on stdin. If the
daemon has instructions for this session, it prints them as additionalContext,
which Claude Code shows to the model. Fails silently (no output) if the
daemon is down, so it never breaks a session.

Enable it in .claude/settings.json (project) or ~/.claude/settings.json:
  {"hooks": {"PostToolUse": [{"matcher": "*", "hooks": [{"type": "command",
     "command": "uv run --project /path/to/pairline python -m pairline.hooks.claude_guidance"}]}]}}
"""

import json
import os
import sys

import httpx

from pairline import DEFAULT_DAEMON_URL


def main() -> None:
    try:
        event = json.load(sys.stdin)
        session_id = event["session_id"]
        reply = httpx.post(
            f"{os.getenv('PAIRLINE_DAEMON_URL', DEFAULT_DAEMON_URL)}/sessions/{session_id}/guidance",
            json={"agent": "claude-code"},
            timeout=2,
        )
        instructions = reply.json().get("instructions") if reply.is_success else []
    except (httpx.HTTPError, ValueError, KeyError):
        return
    if instructions:
        text = "New instructions from your human (follow them):\n" + "\n".join(
            f"- {i}" for i in instructions
        )
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": text,
                    }
                }
            )
        )


if __name__ == "__main__":
    main()
