"""Read a Claude Code session transcript to see what the agent is doing.

Claude Code writes each session to
  ~/.claude/projects/<project folder, with every non-alphanumeric char as "-">/<session id>.jsonl
one JSON record per line. Assistant records hold the tool calls ("tool_use"
blocks). We turn those into short action lines such as "Bash: Run the tests".

Only tool names and a short summary are kept, and they stay on this computer.
"""

import asyncio
import json
import re
from collections.abc import Callable
from pathlib import Path

TAIL_START_BYTES = 256_000  # on start, read only the end of a big transcript
SUMMARY_CHARS = 120


def claude_projects_dir(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".claude" / "projects"


def claude_transcript_path(cwd: str, session_id: str, home: Path | None = None) -> Path:
    folder = re.sub(r"[^A-Za-z0-9-]", "-", cwd)
    return claude_projects_dir(home) / folder / f"{session_id}.jsonl"


def summarize_tool(name: str, tool_input: dict) -> str:
    """One readable line for a tool call."""
    detail = (
        tool_input.get("description")
        or tool_input.get("file_path")
        or tool_input.get("command")
        or tool_input.get("pattern")
        or tool_input.get("url")
        or ""
    )
    detail = " ".join(str(detail).split())  # one line
    if len(detail) > SUMMARY_CHARS:
        detail = detail[: SUMMARY_CHARS - 1] + "…"
    return f"{name}: {detail}" if detail else name


def actions_from_line(line: str) -> list[str]:
    """Tool calls in one transcript line; [] for anything else or bad JSON."""
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(record, dict) or record.get("type") != "assistant":
        return []
    content = (record.get("message") or {}).get("content")
    if not isinstance(content, list):
        return []
    return [
        summarize_tool(block.get("name", "tool"), block.get("input") or {})
        for block in content
        if isinstance(block, dict) and block.get("type") == "tool_use"
    ]


async def follow(
    path: Path,
    on_action: Callable[[str], None],
    poll_s: float = 1.0,
    start_bytes: int = TAIL_START_BYTES,
) -> None:
    """Report tool calls from the end of the file, then from each new line.

    Runs until cancelled. Waits if the file doesn't exist yet. Keeps a partial
    last line in a buffer until the rest of it is written.
    """
    position: int | None = None
    buffer = b""
    while True:
        if path.exists():
            size = path.stat().st_size
            if position is None or size < position:  # first look, or file replaced
                position = max(0, size - start_bytes)
                buffer = b""
                skip_partial_first_line = position > 0
            else:
                skip_partial_first_line = False
            if size > position:
                with path.open("rb") as f:
                    f.seek(position)
                    data = f.read(size - position)
                position = size
                lines = (buffer + data).split(b"\n")
                buffer = lines.pop()  # incomplete last line, if any
                if skip_partial_first_line and lines:
                    lines = lines[1:]
                for raw in lines:
                    for action in actions_from_line(
                        raw.decode("utf-8", errors="replace")
                    ):
                        on_action(action)
        await asyncio.sleep(poll_s)
