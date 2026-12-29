"""Hook for any coding agent: hold a risky shell command until you say yes.

The agent runs this before a tool call, with the event as JSON on stdin. If
the command is risky (pairline.approval.risk: rm, git push, deploys, package
installs, ...), it asks the daemon, which rings your phone and waits for your
yes. It prints the decision in the agent's own hook format:

  --agent claude   Claude Code PreToolUse (tool Bash)
  --agent gemini   Gemini CLI BeforeTool (tool run_shell_command)
  --agent cursor   Cursor beforeShellExecution
  --agent copilot  GitHub Copilot CLI preToolUse (tool bash)

Safe commands pass straight through (no output). If the daemon is down, it
falls back to the agent's own permission prompt where the agent has one
("ask"), and denies otherwise. Set PAIRLINE_APPROVAL_OFFLINE=deny to always
deny.

Give the hook a long timeout (e.g. 600 s) so it can wait for you; see the
README for each agent's settings.
"""

import argparse
import json
import os
import sys
import time
import uuid

import httpx

from pairline import DEFAULT_DAEMON_URL
from pairline.approval import DEFAULT_TIMEOUT_S, risk

SHELL_TOOLS = {"Bash", "run_shell_command", "bash", "shell", "Shell"}


def read_event(agent: str, event: dict) -> tuple[str | None, str, str | None]:
    """(command or None, session id, cwd) from each agent's event shape."""
    session = str(
        event.get("session_id")
        or event.get("conversation_id")
        or event.get("sessionId")
        or "unknown"
    )
    cwd = event.get("cwd")
    if agent == "cursor":
        return event.get("command"), session, cwd
    if agent == "copilot":
        if str(event.get("toolName", "")) not in SHELL_TOOLS:
            return None, session, cwd
        args = event.get("toolArgs") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"command": args}
        return args.get("command"), session, cwd
    if str(event.get("tool_name", "")) not in SHELL_TOOLS:
        return None, session, cwd
    return (event.get("tool_input") or {}).get("command"), session, cwd


def output(agent: str, decision: str, reason: str) -> dict:
    """decision is allow, deny or ask, in the agent's format."""
    if agent == "claude":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    if agent == "cursor":
        return {"permission": decision, "user_message": reason, "agent_message": reason}
    if agent == "copilot":
        return {"permissionDecision": decision, "permissionDecisionReason": reason}
    # gemini: allow or deny; no "ask"
    return {"decision": "deny" if decision != "allow" else "allow", "reason": reason}


def decide(
    agent: str,
    command: str,
    session: str,
    cwd: str | None,
    why: str,
    base: str,
    timeout_s: int,
    poll_s: float = 25,
) -> tuple[str, str]:
    """Ask the daemon and wait. Survives a daemon restart while waiting."""
    key = uuid.uuid4().hex
    body = {
        "agent": {"claude": "claude-code"}.get(agent, agent),
        "session_id": session,
        "command": command,
        "cwd": cwd,
        "timeout_s": timeout_s,
        "idempotency_key": key,
    }
    give_up = time.time() + timeout_s + 60
    request_id = None
    while time.time() < give_up:
        try:
            if request_id is None:
                reply = httpx.post(f"{base}/approvals", json=body, timeout=10)
                reply.raise_for_status()
                request_id = reply.json()["id"]
                view = reply.json()
            else:
                reply = httpx.get(
                    f"{base}/approvals/{request_id}",
                    params={"wait": poll_s},
                    timeout=poll_s + 10,
                )
                reply.raise_for_status()
                view = reply.json()
        except (httpx.HTTPError, ValueError, KeyError):
            if request_id is None:
                raise  # never reached the daemon: the caller falls back
            time.sleep(1)  # the daemon is restarting: keep waiting
            continue
        if view.get("status") in ("allowed", "denied"):
            note = view.get("note") or ""
            return view["decision"], f"Pairline: {note}"
    return "deny", "Pairline: no decision in time, so it was denied."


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
    command, session, cwd = read_event(args.agent, event)
    why = risk(command) if command else None
    if not why:
        if args.agent == "cursor":
            print(json.dumps({"permission": "allow"}))
        return
    base = os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL)
    timeout_s = int(os.getenv("PAIRLINE_APPROVAL_TIMEOUT_S", DEFAULT_TIMEOUT_S))
    try:
        decision, reason = decide(
            args.agent, command, session, cwd, why, base, timeout_s
        )
    except (httpx.HTTPError, ValueError, KeyError):
        offline = os.getenv("PAIRLINE_APPROVAL_OFFLINE", "ask")
        decision = "ask" if offline == "ask" and args.agent != "gemini" else "deny"
        reason = f"Pairline daemon is not running; this command {why}."
    print(json.dumps(output(args.agent, decision, reason)))


if __name__ == "__main__":
    main()
