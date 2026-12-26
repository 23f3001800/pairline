"""Tests for the pairline MCP server. Nothing here calls a real agent or AWS."""

import asyncio
import json
import sys

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from servers import answer_human
from servers import pairline_mcp as server

pytestmark = pytest.mark.anyio  # run the async tests on asyncio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def tmp_inbox(tmp_path, monkeypatch):
    """Every test gets its own empty inbox folder."""
    monkeypatch.setenv("PAIRLINE_INBOX", str(tmp_path))
    return tmp_path


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_report_status_records_the_update(tmp_inbox):
    reply = server.report_status("Wrote the tests", "tests")

    assert reply == "Status recorded: [tests] Wrote the tests"
    [record] = read_jsonl(tmp_inbox / "status.jsonl")
    assert record["step"] == "tests" and record["summary"] == "Wrote the tests"


@pytest.mark.parametrize("summary, step", [("", "tests"), ("ok", "  ")])
def test_report_status_rejects_empty_fields(summary, step):
    with pytest.raises(ValueError):
        server.report_status(summary, step)


async def answer_when_asked(choice):
    """Play the human: wait for a question to appear, then answer it."""
    for _ in range(200):
        pending = answer_human.pending_questions()
        if pending:
            answer_human.save_answer(pending[0], choice)
            return
        await asyncio.sleep(0.01)
    raise AssertionError("no question appeared")


async def test_ask_human_returns_the_humans_choice(tmp_inbox):
    result, _ = await asyncio.gather(
        server.ask_human("Delete the old table?", ["yes", "no"], timeout_s=5),
        answer_when_asked("no"),
    )

    assert result == "The human chose: no"
    assert list((tmp_inbox / "questions").iterdir()) == []  # cleaned up


async def test_ask_human_times_out_and_cleans_up(tmp_inbox):
    result = await server.ask_human("Anyone there?", ["yes", "no"], timeout_s=1)

    assert result.startswith("No answer within 1 seconds")
    assert list((tmp_inbox / "questions").iterdir()) == []


@pytest.mark.parametrize(
    "question, options, timeout_s, message",
    [
        ("", ["a", "b"], 5, "question"),
        ("Pick", ["only"], 5, "at least 2"),
        ("Pick", ["a", "a"], 5, "different"),
        ("Pick", ["a", "b"], 0, "timeout_s"),
        ("Pick", ["a", "b"], 601, "timeout_s"),
    ],
)
async def test_ask_human_validates_its_inputs(question, options, timeout_s, message):
    with pytest.raises(ValueError, match=message):
        await server.ask_human(question, options, timeout_s)


def test_an_answer_must_be_one_of_the_options(tmp_inbox):
    path = tmp_inbox / "questions" / "abc.json"
    server.write_json_atomically(
        path, {"id": "abc", "question": "Pick", "options": ["a", "b"]}
    )

    with pytest.raises(ValueError):
        answer_human.save_answer(path, "c")


def test_call_human_only_logs_for_now(tmp_inbox):
    reply = server.call_human("Tests fail on main and I can't see why", "high")

    assert "Nobody is paged" in reply
    [record] = read_jsonl(tmp_inbox / "calls.jsonl")
    assert record["urgency"] == "high"


async def test_works_end_to_end_over_stdio(tmp_inbox):
    """Start the real server as a subprocess and talk MCP to it over stdio."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "servers.pairline_mcp"],
        env={"PAIRLINE_INBOX": str(tmp_inbox), "PATH": ""},
        cwd=str(server.REPO_ROOT),
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
        await s.initialize()
        tools = await s.list_tools()
        result = await s.call_tool(
            "report_status", {"summary": "Hello over stdio", "step": "e2e"}
        )

    assert {t.name for t in tools.tools} == {"report_status", "ask_human", "call_human"}
    assert "Status recorded" in result.content[0].text
    assert read_jsonl(tmp_inbox / "status.jsonl")[0]["summary"] == "Hello over stdio"
