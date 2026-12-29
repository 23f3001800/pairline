"""The live activity feed: what your agents are doing, in order, for the call.

Agents' after-tool hooks send each finished tool call (pairline/hooks/
activity.py), and everything else a session records (status reports, calls
to you, approvals, Claude Code's transcript) joins the same feed. On a call,
the call agent passes new entries to your phone, which shows them as a live
timeline.

Each entry is short, masked (secrets never leave the laptop in it) and the
same shape for every agent:
  {"seq", "time", "session_id", "agent", "kind", "title", "detail", "ok"}
kind: edit | run | read | search | web | tool | status | call | approval | note
ok:   True / False for finished tool calls, None when it doesn't apply
"""

from __future__ import annotations

import json
import re
from collections import deque
from datetime import UTC, datetime
from pathlib import PurePath

from pairline.guard import local_mask

MAX_ENTRIES = 500
DETAIL_CHARS = 400
TITLE_CHARS = 140

# What pytest, jest, vitest, go test, cargo test etc. print at the end.
_TESTS = re.compile(
    r"(\d+\s+(?:passed|failed|errors?|skipped)(?:,\s*\d+\s+\w+)*)|(Tests?:\s+[^\n]+)",
    re.IGNORECASE,
)
_FAILED = re.compile(r"\b(\d+\s+failed|FAILED|Error:|Traceback|error\[)", re.IGNORECASE)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _short(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tail(text: str, limit: int = DETAIL_CHARS) -> str:
    """The end of some output: where results and errors are."""
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-(limit - 1) :]


def _rel(path: str, cwd: str | None) -> str:
    """A file path relative to the project, so no home directory is shown."""
    if not path:
        return path
    if cwd:
        try:
            return str(PurePath(path).relative_to(cwd))
        except ValueError:
            pass
    return PurePath(path).name if PurePath(path).is_absolute() else path


def _lines(text: str | None) -> int:
    return len(text.splitlines()) if text else 0


def _as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
            return loaded if isinstance(loaded, dict) else {"output": value}
        except ValueError:
            return {"output": value}
    return {}


def _output(response) -> str:
    """The text a tool printed, from the many shapes agents report it in."""
    if isinstance(response, str):
        return response
    r = _as_dict(response)
    parts = [
        r.get(k)
        for k in ("stdout", "stderr", "output", "textResultForLlm", "content", "result")
    ]
    if isinstance(r.get("llmContent"), str):
        parts.append(r["llmContent"])
    return "\n".join(p for p in parts if isinstance(p, str))


def _failed(response, text: str) -> bool:
    r = _as_dict(response)
    if r.get("interrupted") or r.get("is_error") or r.get("error"):
        return True
    if r.get("resultType") in ("failure", "rejected", "denied"):
        return True
    code = r.get("exit_code", r.get("exitCode", r.get("returncode")))
    if isinstance(code, int) and code != 0:
        return True
    return bool(_FAILED.search(text))


# Tool names, by what they do. Claude Code, Gemini CLI, Copilot CLI, Codex.
_RUN = {"bash", "run_shell_command", "shell", "exec_command", "powershell"}
_EDIT = {
    "edit",
    "multiedit",
    "write",
    "write_file",
    "replace",
    "str_replace_editor",
    "create",
    "notebookedit",
    "apply_patch",
    "edit_file",
}
_READ = {"read", "read_file", "read_many_files", "view", "notebookread"}
_SEARCH = {"grep", "glob", "search_file_content", "list_directory", "ls", "find"}
_WEB = {"webfetch", "websearch", "web_fetch", "google_web_search", "fetch"}


def _from_tool(name: str, args: dict, response, cwd: str | None) -> dict:
    key = name.lower()
    if key in _RUN:
        command = args.get("command") or args.get("cmd") or ""
        if isinstance(command, list):
            command = " ".join(map(str, command))
        text = _output(response)
        tests = _TESTS.search(text)
        failed = _failed(response, text)
        summary = tests.group(0) if tests else ("failed" if failed else "done")
        return {
            "kind": "run",
            "title": f"Ran {command}",
            "detail": f"{summary}\n{_tail(text)}" if text else summary,
            "ok": not failed,
        }
    if key in _EDIT:
        path = _rel(
            args.get("file_path")
            or args.get("path")
            or args.get("absolute_path")
            or "",
            cwd,
        )
        if key in ("write", "write_file", "create"):
            body = args.get("content") or args.get("file_text") or ""
            change = f"+{_lines(body)}"
            verb = "Wrote"
        else:
            edits = args.get("edits") or [args]
            added = sum(
                _lines(e.get("new_string") or e.get("new_str"))
                for e in edits
                if isinstance(e, dict)
            )
            removed = sum(
                _lines(e.get("old_string") or e.get("old_str"))
                for e in edits
                if isinstance(e, dict)
            )
            change = f"+{added} −{removed}"
            verb = "Edited"
        return {
            "kind": "edit",
            "title": f"{verb} {path or 'a file'}",
            "detail": change,
            "ok": not _failed(response, ""),
            "file": path,
        }
    if key in _READ:
        path = _rel(
            args.get("file_path")
            or args.get("path")
            or args.get("absolute_path")
            or "",
            cwd,
        )
        return {
            "kind": "read",
            "title": f"Read {path or 'files'}",
            "detail": "",
            "ok": None,
        }
    if key in _SEARCH:
        what = args.get("pattern") or args.get("query") or args.get("path") or ""
        return {
            "kind": "search",
            "title": f"Searched {what}".strip(),
            "detail": "",
            "ok": None,
        }
    if key in _WEB:
        what = args.get("url") or args.get("query") or ""
        return {
            "kind": "web",
            "title": f"Looked up {what}".strip(),
            "detail": "",
            "ok": None,
        }
    text = _output(response)
    return {
        "kind": "tool",
        "title": f"Used {name}",
        "detail": _tail(text, 200),
        "ok": not _failed(response, ""),
    }


def describe(agent: str, event: dict, cwd: str | None = None) -> dict | None:
    """One feed entry from an agent's after-tool hook event; None to skip it.

    Claude Code PostToolUse / Gemini CLI AfterTool: tool_name, tool_input,
    tool_response. Copilot CLI postToolUse: toolName, toolArgs (JSON text),
    toolResult. Cursor: afterShellExecution (command, output) and
    afterFileEdit (file_path, edits).
    """
    cwd = cwd or event.get("cwd")
    if "tool_name" in event:
        name = event["tool_name"]
        if name.startswith(("mcp__pairline", "pairline")):
            return None  # Pairline's own tools are already in the feed
        entry = _from_tool(
            name, _as_dict(event.get("tool_input")), event.get("tool_response"), cwd
        )
    elif "toolName" in event:
        entry = _from_tool(
            event["toolName"],
            _as_dict(event.get("toolArgs")),
            event.get("toolResult"),
            cwd,
        )
    elif event.get("hook_event_name") == "afterShellExecution" or (
        "command" in event and "output" in event
    ):
        entry = _from_tool("shell", {"command": event.get("command", "")}, event, cwd)
    elif event.get("hook_event_name") == "afterFileEdit" or "edits" in event:
        entry = _from_tool(
            "edit",
            {
                "file_path": event.get("file_path", ""),
                "edits": event.get("edits") or [],
            },
            None,
            cwd,
        )
    else:
        return None
    return clean(entry)


def clean(entry: dict) -> dict:
    """Mask secrets and cut to size: the feed leaves the laptop."""
    out = dict(entry)
    out["title"] = _short(local_mask(entry.get("title", ""))[0], TITLE_CHARS)
    out["detail"] = _short(
        local_mask(entry.get("detail", "") or "")[0], DETAIL_CHARS + 60
    )
    return out


# Actions a session records itself (sessions.Session.record_action), as feed entries.
_ACTION_KIND = {
    "report_status": "status",
    "call_human": "call",
    "approval_requested": "approval",
    "approval_decided": "approval",
}


def from_action(action: dict) -> dict | None:
    kind = action.get("kind", "")
    if kind == "activity":
        return None  # already in the feed, with more detail
    detail = action.get("detail", "")
    if action.get("source") == "transcript":
        return clean({"kind": "tool", "title": detail, "detail": "", "ok": None})
    mapped = _ACTION_KIND.get(kind, "note")
    titles = {
        "status": "Status",
        "call": "Called you",
        "approval": "Approval",
        "note": kind.replace("_", " ").capitalize(),
    }
    return clean(
        {"kind": mapped, "title": titles[mapped], "detail": detail, "ok": None}
    )


class Feed:
    """The last MAX_ENTRIES entries across all sessions, numbered in order."""

    def __init__(self, max_entries: int = MAX_ENTRIES) -> None:
        self.entries: deque[dict] = deque(maxlen=max_entries)
        self.seq = 0
        # Sessions whose hooks report tool calls: their transcript copies are
        # left out, so a tool call isn't shown twice.
        self.hooked: set[str] = set()

    def add(
        self, session_id: str, agent: str, entry: dict, source: str = "hook"
    ) -> dict | None:
        if source == "hook":
            self.hooked.add(session_id)
        elif source == "transcript" and session_id in self.hooked:
            return None
        self.seq += 1
        full = {
            "seq": self.seq,
            "time": now(),
            "session_id": session_id,
            "agent": agent,
            **entry,
        }
        self.entries.append(full)
        return full

    def after(self, seq: int, limit: int = 100) -> list[dict]:
        """Entries newer than seq, oldest first (at most the newest `limit`)."""
        newer = [e for e in self.entries if e["seq"] > seq]
        return newer[-limit:]
