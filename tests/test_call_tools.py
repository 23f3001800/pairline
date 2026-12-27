"""Call-agent tools against 10 recorded real agent sessions. No model calls."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from pairline import call_tools
from pairline.sources import FixtureSource

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
SESSION_FILES = sorted((FIXTURES / "sessions").glob("*.json"))
QUESTIONS = json.loads((FIXTURES / "status_questions.json").read_text())
LATER = datetime.fromisoformat("2026-12-27T07:00:00+00:00")


@pytest.fixture
def anyio_backend():
    return "asyncio"


def source(*names: str) -> FixtureSource:
    return FixtureSource.from_files(
        [FIXTURES / "sessions" / f"{n}.json" for n in names]
    )


async def fake_summary(prompt: str) -> str:
    return "SUMMARY"


def test_ten_real_sessions_from_two_agents_are_recorded():
    fixtures = [json.loads(p.read_text()) for p in SESSION_FILES]
    assert len(fixtures) == 10
    assert {f["recorded_with"] for f in fixtures} == {"claude", "gemini"}
    for f in fixtures:
        assert f["session"]["status"], f["name"]  # every agent reported
        text = json.dumps(f)
        assert "/home/" not in text and "/tmp/" not in text, f["name"]  # scrubbed


def test_twenty_questions_point_at_recorded_sessions():
    names = {p.stem for p in SESSION_FILES}
    assert len(QUESTIONS) == 20
    assert [q["id"] for q in QUESTIONS] == list(range(1, 21))
    for q in QUESTIONS:
        assert set(q["fixtures"]) <= names, q["id"]


@pytest.mark.parametrize("path", SESSION_FILES, ids=lambda p: p.stem)
async def test_status_names_the_step_for_every_session(path):
    fixture = json.loads(path.read_text())
    status = fixture["session"]["status"]

    text = await call_tools.get_status(source(path.stem), now=LATER)

    assert f"step '{status['step']}'" in text
    assert status["summary"] in text
    assert fixture["session"]["agent"] in text


async def test_status_lists_all_agents_newest_first():
    text = await call_tools.get_status(source("01-multiply", "10-gitignore"), now=LATER)
    lines = text.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("gemini-cli") and lines[1].startswith("claude-code")


async def test_agent_name_picks_one_session_and_unknown_names_say_so():
    both = source("01-multiply", "10-gitignore")
    assert "gemini" not in await call_tools.get_status(both, "claude", now=LATER)
    missing = await call_tools.get_status(both, "codex", now=LATER)
    assert "No agent matches 'codex'" in missing and "claude-code" in missing


async def test_recent_actions_respects_n_and_its_limits():
    s = source("08-divide")
    three = await call_tools.get_recent_actions(s, 3, now=LATER)
    assert three.startswith("Last 3 action(s)") and three.count("\n- ") == 3
    assert "Last 1 action(s)" in await call_tools.get_recent_actions(s, 0, now=LATER)
    many = await call_tools.get_recent_actions(s, 500, now=LATER)
    assert many.count("\n- ") == len(
        json.loads((FIXTURES / "sessions/08-divide.json").read_text())["session"][
            "actions"
        ]
    )


async def test_diff_summary_has_the_stat_and_the_model_summary():
    text = await call_tools.get_diff_summary(
        source("02-average-bug"), summarize=fake_summary
    )
    assert "calc.py" in text and "test_calc.py" in text and "2 files changed" in text
    assert text.endswith("Summary (Nova 2 Lite): SUMMARY")


async def test_diff_summary_of_untouched_repo_skips_the_model():
    called = []

    async def spy(prompt):
        called.append(prompt)
        return "x"

    text = await call_tools.get_diff_summary(source("05-explain"), summarize=spy)
    assert "no uncommitted changes" in text and called == []


async def test_new_files_count_as_changes():
    text = await call_tools.get_diff_summary(
        source("10-gitignore"), summarize=fake_summary
    )
    assert "New untracked files: .gitignore" in text


async def test_a_failed_summary_still_returns_the_stat():
    async def broken(prompt):
        raise RuntimeError("Bedrock down")

    text = await call_tools.get_diff_summary(source("06-type-hints"), summarize=broken)
    assert "2 files changed" in text and "(summary unavailable)" in text


async def test_no_sessions_is_said_plainly():
    empty = FixtureSource([])
    for text in (
        await call_tools.get_status(empty),
        await call_tools.get_recent_actions(empty),
        await call_tools.get_diff_summary(empty, summarize=fake_summary),
    ):
        assert text == call_tools.NO_SESSIONS


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (5, "just now"),
        (60, "1 minute ago"),
        (125, "2 minutes ago"),
        (7200, "2 hours ago"),
        (172800, "2 days ago"),
    ],
)
def test_ago(seconds, expected):
    then = datetime.fromtimestamp(LATER.timestamp() - seconds, LATER.tzinfo).isoformat()
    assert call_tools.ago(then, LATER) == expected


async def test_actions_are_labelled_with_the_step_they_happened_in():
    text = await call_tools.get_recent_actions(source("08-divide"), 20, now=LATER)
    assert "during step 'coding', tool call:" in text
    assert "during step 'tests'" in text


async def test_status_mentions_a_request_for_help():
    text = await call_tools.get_status(source("07-blocked"), now=LATER)
    assert "asked for a human to step in" in text


async def test_status_says_when_an_instruction_is_not_picked_up_yet():
    fixture = json.loads((FIXTURES / "sessions/01-multiply.json").read_text())
    fixture["session"]["pending_instructions"] = [
        {
            "time": "2026-12-27T06:40:00+00:00",
            "text": "Change of plan: Use Postgres\n  Reference picture: x.jpg",
        }
    ]
    text = await call_tools.get_status(FixtureSource([fixture]), now=LATER)
    assert "hasn't picked up 1 instruction(s)" in text
    assert '"Change of plan: Use Postgres"' in text  # first line only
