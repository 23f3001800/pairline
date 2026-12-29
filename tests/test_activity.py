"""The live activity feed: hook events from each agent become one masked timeline."""

import io
import json

import httpx
import pytest

from pairline import activity, daemon
from pairline.hooks import activity as hook
from pairline.relay_protocol import allowed

pytestmark = pytest.mark.anyio
FAKE_KEY = "AKIA" + "Q" * 16  # built at runtime: not a real key in the repo


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    app = daemon.create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://daemon"
        ) as c,
    ):
        yield c


def test_claude_bash_with_test_results():
    entry = activity.describe(
        "claude-code",
        {
            "tool_name": "Bash",
            "tool_input": {"command": "uv run pytest -q"},
            "tool_response": {"stdout": "....\n41 passed in 2.10s", "stderr": ""},
        },
    )
    assert entry["kind"] == "run" and entry["ok"] is True
    assert entry["title"] == "Ran uv run pytest -q"
    assert entry["detail"].startswith("41 passed")


def test_a_failing_command_is_marked_failed():
    entry = activity.describe(
        "claude-code",
        {
            "tool_name": "Bash",
            "tool_input": {"command": "pytest"},
            "tool_response": {"stdout": "2 failed, 39 passed", "stderr": ""},
        },
    )
    assert entry["ok"] is False and "2 failed" in entry["detail"]


def test_edits_show_lines_changed_relative_to_the_project():
    entry = activity.describe(
        "claude-code",
        {
            "tool_name": "Edit",
            "cwd": "/work/app",
            "tool_input": {
                "file_path": "/work/app/src/db.py",
                "old_string": "a\nb",
                "new_string": "a\nb\nc\nd",
            },
            "tool_response": {},
        },
    )
    assert entry == {
        "kind": "edit",
        "title": "Edited src/db.py",
        "detail": "+4 −2",
        "ok": True,
        "file": "src/db.py",
    }


def test_paths_outside_the_project_show_only_the_file_name():
    entry = activity.describe(
        "gemini-cli",
        {
            "tool_name": "read_file",
            "tool_input": {"absolute_path": "/somewhere/else/notes.md"},
            "tool_response": {},
        },
        cwd="/work/app",
    )
    assert entry["title"] == "Read notes.md"


def test_gemini_copilot_and_cursor_shapes():
    gemini = activity.describe(
        "gemini-cli",
        {
            "tool_name": "run_shell_command",
            "tool_input": {"command": "npm test"},
            "tool_response": {"llmContent": "Tests: 12 passed, 12 total"},
        },
    )
    assert gemini["kind"] == "run" and "12 passed" in gemini["detail"]
    copilot = activity.describe(
        "copilot",
        {
            "toolName": "bash",
            "toolArgs": json.dumps({"command": "make build"}),
            "toolResult": {
                "resultType": "failure",
                "textResultForLlm": "make: *** Error 2",
            },
        },
    )
    assert copilot["title"] == "Ran make build" and copilot["ok"] is False
    cursor_run = activity.describe(
        "cursor",
        {"hook_event_name": "afterShellExecution", "command": "ls", "output": "a b"},
    )
    assert cursor_run["kind"] == "run"
    cursor_edit = activity.describe(
        "cursor",
        {
            "hook_event_name": "afterFileEdit",
            "file_path": "/w/x.ts",
            "edits": [{"old_string": "a", "new_string": "b\nc"}],
            "cwd": "/w",
        },
    )
    assert cursor_edit["title"] == "Edited x.ts" and cursor_edit["detail"] == "+2 −1"


def test_secrets_are_masked_before_they_leave_the_laptop():
    entry = activity.describe(
        "claude-code",
        {
            "tool_name": "Bash",
            "tool_input": {"command": f"export KEY={FAKE_KEY}"},
            "tool_response": {"stdout": f"key is {FAKE_KEY}"},
        },
    )
    assert FAKE_KEY not in json.dumps(entry)
    assert "{AWS_ACCESS_KEY_ID}" in entry["title"]


def test_long_output_keeps_the_end():
    text = "x" * 5000 + "\nFINAL LINE"
    entry = activity.describe(
        "claude-code",
        {
            "tool_name": "Bash",
            "tool_input": {"command": "build"},
            "tool_response": {"stdout": text},
        },
    )
    assert entry["detail"].endswith("FINAL LINE") and len(entry["detail"]) < 500


def test_pairline_tools_and_unknown_events_are_skipped():
    assert (
        activity.describe("claude-code", {"tool_name": "mcp__pairline__report_status"})
        is None
    )
    assert activity.describe("claude-code", {"something": "else"}) is None


def test_feed_numbers_entries_and_drops_transcript_copies_once_hooked():
    feed = activity.Feed(max_entries=3)
    feed.add(
        "s1", "claude-code", {"kind": "tool", "title": "Read a"}, source="transcript"
    )
    feed.add("s1", "claude-code", {"kind": "run", "title": "Ran x"}, source="hook")
    assert (
        feed.add(
            "s1", "claude-code", {"kind": "tool", "title": "dup"}, source="transcript"
        )
        is None
    )
    for i in range(3):
        feed.add("s2", "gemini-cli", {"kind": "run", "title": f"n{i}"})
    assert [e["seq"] for e in feed.after(0)] == [3, 4, 5]  # only the newest 3 kept
    assert [e["title"] for e in feed.after(4)] == ["n2"]


async def test_daemon_feed_from_hooks_and_status(client):
    await client.post(
        "/sessions/s1/register", json={"agent": "claude-code", "cwd": "/work"}
    )
    await client.post(
        "/sessions/s1/status",
        json={
            "agent": "claude-code",
            "summary": "Moving db.py to Postgres",
            "step": "coding",
        },
    )
    r = await client.post(
        "/sessions/s1/activity",
        json={
            "agent": "claude-code",
            "event": {
                "tool_name": "Bash",
                "tool_input": {"command": "pytest"},
                "tool_response": {"stdout": "41 passed"},
            },
        },
    )
    assert r.json()["recorded"] is True
    feed = (await client.get("/activity/after/0")).json()
    kinds = [(e["kind"], e["title"]) for e in feed["events"]]
    assert ("status", "Status") in kinds and ("run", "Ran pytest") in kinds
    assert [e["kind"] for e in feed["events"]].count("run") == 1  # not twice
    last = feed["last"]
    assert (await client.get(f"/activity/after/{last}")).json()["events"] == []
    # It's an agent action too: the session shows it.
    actions = (await client.get("/sessions")).json()[0]["actions"]
    assert actions[-1]["kind"] == "activity"


async def test_claude_hook_takes_guidance_others_do_not(client):
    await client.post(
        "/sessions/s1/register", json={"agent": "claude-code", "cwd": "/w"}
    )
    await client.post("/sessions/s1/instructions", json={"text": "Use Postgres"})
    event = {
        "tool_name": "Read",
        "tool_input": {"file_path": "/w/a.py"},
        "tool_response": {},
    }
    other = await client.post(
        "/sessions/s1/activity", json={"agent": "gemini-cli", "event": event}
    )
    assert other.json()["instructions"] == []
    claude = await client.post(
        "/sessions/s1/activity",
        json={"agent": "claude-code", "event": event, "take_guidance": True},
    )
    assert [i for i in claude.json()["instructions"]] and "Postgres" in json.dumps(
        claude.json()["instructions"]
    )


def test_the_relay_lets_the_feed_through_and_nothing_else_new():
    assert allowed("GET", "/activity/after/0")
    assert allowed("GET", "/activity/after/12345")
    assert not allowed("GET", "/activity/after/x")
    assert not allowed("POST", "/sessions/s1/activity")  # only agents on the laptop


def test_hook_is_silent_when_the_daemon_is_down(monkeypatch, capsys):
    monkeypatch.setenv("PAIRLINE_DAEMON_URL", "http://127.0.0.1:9")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"tool_name": "Bash"})))
    hook.main(["--agent", "claude"])
    assert capsys.readouterr().out == ""


def test_hook_prints_guidance_for_claude(monkeypatch, capsys):
    def fake_post(url, json, timeout):
        assert url.endswith("/sessions/abc/activity") and json["take_guidance"] is True
        return httpx.Response(200, json={"instructions": ["Use Postgres"]})

    monkeypatch.setattr(hook.httpx, "post", fake_post)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"session_id": "abc"})))
    hook.main(["--agent", "claude"])
    out = json.loads(capsys.readouterr().out)
    assert "Use Postgres" in out["hookSpecificOutput"]["additionalContext"]
