import json
from pathlib import Path

from pairline.transcript import (
    actions_from_line,
    claude_transcript_path,
    summarize_tool,
)


def test_transcript_path_matches_claude_codes_folder_naming():
    path = claude_transcript_path(
        "/home/vikas/chime-", "abc-123", home=Path("/home/vikas")
    )
    assert path == Path("/home/vikas/.claude/projects/-home-vikas-chime-/abc-123.jsonl")


def test_tool_calls_are_read_from_assistant_lines_only():
    assistant = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "text", "text": "Let me look."},
                {
                    "type": "tool_use",
                    "name": "Read",
                    "input": {"file_path": "/repo/app.py"},
                },
                {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
            ]
        },
    }
    assert actions_from_line(json.dumps(assistant)) == [
        "Read: /repo/app.py",
        "Bash: ls",
    ]
    assert (
        actions_from_line(json.dumps({"type": "user", "message": {"content": "hi"}}))
        == []
    )
    assert actions_from_line("not json {") == []
    assert actions_from_line("[1, 2]") == []


def test_summaries_are_one_short_line():
    long = summarize_tool("Bash", {"command": "echo " + "x" * 500 + "\nnext line"})
    assert "\n" not in long and len(long) <= len("Bash: ") + 120
    assert summarize_tool("TaskStop", {}) == "TaskStop"
