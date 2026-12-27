"""Daemon tests, including two agents talking to it at the same time.

The app runs in-process through httpx's ASGI transport: no port, no network.
"""

import asyncio
import json

import httpx
import pytest

from pairline import daemon
from pairline.sessions import MAX_ACTIONS

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    app = daemon.create_app()
    async with app.router.lifespan_context(app):  # start/stop like uvicorn would
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://daemon"
        ) as c:
            yield c


async def wait_for(check, timeout_s=3.0):
    """Poll an async check until it returns something truthy."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        result = await check()
        if result:
            return result
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


async def sessions(client) -> dict[str, dict]:
    return {s["id"]: s for s in (await client.get("/sessions")).json()}


async def test_two_agents_keep_separate_sessions(client):
    await asyncio.gather(
        client.post(
            "/sessions/A/status",
            json={"agent": "claude-code", "summary": "Writing tests", "step": "tests"},
        ),
        client.post(
            "/sessions/B/status",
            json={"agent": "gemini-cli", "summary": "Reading docs", "step": "planning"},
        ),
    )

    found = await sessions(client)
    assert found["A"]["agent"] == "claude-code"
    assert found["A"]["status"]["summary"] == "Writing tests"
    assert found["B"]["agent"] == "gemini-cli"
    assert found["B"]["status"]["step"] == "planning"


async def test_two_agents_ask_at_once_and_each_gets_its_own_answer(client):
    ask_a = asyncio.create_task(
        client.post(
            "/sessions/A/questions",
            json={
                "agent": "claude-code",
                "question": "Drop the table?",
                "options": ["yes", "no"],
                "timeout_s": 5,
            },
        )
    )
    ask_b = asyncio.create_task(
        client.post(
            "/sessions/B/questions",
            json={
                "agent": "gemini-cli",
                "question": "Use SQLite?",
                "options": ["SQLite", "DynamoDB"],
                "timeout_s": 5,
            },
        )
    )

    async def two_pending():
        pending = (await client.get("/questions")).json()
        return pending if len(pending) == 2 else None

    pending = {q["session_id"]: q for q in await wait_for(two_pending)}
    # While waiting, /sessions shows each question under its own agent.
    found = await sessions(client)
    assert [q["question"] for q in found["A"]["pending_questions"]] == [
        "Drop the table?"
    ]
    assert [q["question"] for q in found["B"]["pending_questions"]] == ["Use SQLite?"]

    # Answer B first, to prove answers aren't matched by order.
    assert (
        await client.post(
            f"/questions/{pending['B']['id']}/answer", json={"choice": "SQLite"}
        )
    ).is_success
    assert (
        await client.post(
            f"/questions/{pending['A']['id']}/answer", json={"choice": "no"}
        )
    ).is_success

    reply_a, reply_b = (await ask_a).json(), (await ask_b).json()
    assert reply_a == {"answered": True, "choice": "no", "instructions": []}
    assert reply_b == {"answered": True, "choice": "SQLite", "instructions": []}
    assert (await client.get("/questions")).json() == []


async def test_instructions_reach_only_their_agent_once(client):
    for sid, agent in (("A", "claude-code"), ("B", "gemini-cli")):
        await client.post(
            f"/sessions/{sid}/status",
            json={"agent": agent, "summary": "Working", "step": "code"},
        )

    await client.post(
        "/sessions/A/instructions", json={"text": "Stop and run the tests"}
    )
    assert (await sessions(client))["A"]["pending_instructions"][0][
        "text"
    ] == "Stop and run the tests"

    reply_b = await client.post(
        "/sessions/B/status",
        json={"agent": "gemini-cli", "summary": "Still working", "step": "code"},
    )
    reply_a = await client.post(
        "/sessions/A/status",
        json={"agent": "claude-code", "summary": "Still working", "step": "code"},
    )
    again_a = await client.post(
        "/sessions/A/status",
        json={"agent": "claude-code", "summary": "Running tests", "step": "tests"},
    )

    assert reply_b.json()["instructions"] == []
    assert reply_a.json()["instructions"] == ["Stop and run the tests"]
    assert again_a.json()["instructions"] == []  # delivered once


async def test_unanswered_question_times_out_and_is_cleared(client):
    reply = await client.post(
        "/sessions/A/questions",
        json={
            "agent": "claude-code",
            "question": "Anyone?",
            "options": ["yes", "no"],
            "timeout_s": 1,
        },
    )

    assert reply.json()["answered"] is False
    assert (await client.get("/questions")).json() == []
    kinds = [a["kind"] for a in (await sessions(client))["A"]["actions"]]
    assert kinds[-2:] == ["ask_human", "ask_human_timeout"]


async def test_answers_are_checked(client):
    ask = asyncio.create_task(
        client.post(
            "/sessions/A/questions",
            json={
                "agent": "claude-code",
                "question": "Pick",
                "options": ["a", "b"],
                "timeout_s": 5,
            },
        )
    )

    async def one_pending():
        return (await client.get("/questions")).json()

    [q] = await wait_for(one_pending)
    assert (
        await client.post(f"/questions/{q['id']}/answer", json={"choice": "c"})
    ).status_code == 422
    assert (
        await client.post("/questions/nope/answer", json={"choice": "a"})
    ).status_code == 404
    await client.post(f"/questions/{q['id']}/answer", json={"choice": "a"})
    assert (await ask).json()["choice"] == "a"


@pytest.mark.parametrize(
    "body",
    [
        {"question": "Pick", "options": ["only"], "timeout_s": 5},
        {"question": "Pick", "options": ["a", "a"], "timeout_s": 5},
        {"question": "Pick", "options": ["a", "b"], "timeout_s": 0},
        {"question": "Pick", "options": ["a", "b"], "timeout_s": 601},
        {"question": "  ", "options": ["a", "b"], "timeout_s": 5},
    ],
)
async def test_bad_questions_are_rejected(client, body):
    reply = await client.post(
        "/sessions/A/questions", json={"agent": "claude-code", **body}
    )
    assert reply.status_code == 422


async def test_bad_urgency_and_unknown_session_are_rejected(client):
    bad = await client.post(
        "/sessions/A/call_human",
        json={"agent": "x", "reason": "help", "urgency": "panic"},
    )
    unknown = await client.post("/sessions/nobody/instructions", json={"text": "hi"})
    assert bad.status_code == 422
    assert unknown.status_code == 404


async def test_only_the_last_20_actions_are_kept(client):
    for n in range(MAX_ACTIONS + 5):
        await client.post(
            "/sessions/A/status",
            json={"agent": "claude-code", "summary": f"step {n}", "step": "loop"},
        )

    actions = (await sessions(client))["A"]["actions"]
    assert len(actions) == MAX_ACTIONS
    assert actions[-1]["detail"] == f"[loop] step {MAX_ACTIONS + 4}"


async def test_claude_code_transcript_tool_calls_become_actions(client, tmp_path):
    transcript = tmp_path / "session.jsonl"
    tool_call = {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "name": "Bash",
                    "input": {"command": "pytest", "description": "Run the tests"},
                }
            ]
        },
    }
    transcript.write_text(
        json.dumps({"type": "user"}) + "\n" + json.dumps(tool_call) + "\n"
    )

    await client.post(
        "/sessions/A/register",
        json={"agent": "claude-code", "transcript_path": str(transcript)},
    )

    async def transcript_actions():
        return [
            a
            for a in (await sessions(client))["A"]["actions"]
            if a["source"] == "transcript"
        ]

    [action] = await wait_for(transcript_actions)
    assert action["detail"] == "Bash: Run the tests"

    # A new line written later is picked up too.
    later = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": "app.py"}}
            ]
        },
    }
    with transcript.open("a") as f:
        f.write(json.dumps(later) + "\n")

    async def two_actions():
        found = await transcript_actions()
        return found if len(found) == 2 else None

    assert (await wait_for(two_actions))[-1]["detail"] == "Edit: app.py"


def test_daemon_listens_on_localhost_only():
    assert daemon.HOST == "127.0.0.1"
