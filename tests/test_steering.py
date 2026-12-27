"""Steering flow: parse -> read back -> wait for yes -> deliver -> log outcome."""

import asyncio
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from pairline import daemon
from pairline.steering import (
    Steer,
    instruction_text,
    is_yes,
    read_back_text,
    rule_parser,
)

pytestmark = pytest.mark.anyio
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAID = "Tell it to use Postgres, not SQLite, in db.py"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize(
    ("said", "action", "files"),
    [
        (SAID, "redirect", ["db.py"]),
        ("Pause after the tests", "pause", []),
        ("Hold on, wait before touching api/routes.py", "pause", ["api/routes.py"]),
        ("OK, carry on", "resume", []),
        ("The answer is the second option", "answer", []),
        ("Rename utils.py to helpers.py", "redirect", ["utils.py", "helpers.py"]),
    ],
)
def test_rule_parser(said, action, files):
    steer = rule_parser(said)
    assert (steer.action, steer.files) == (action, files)


def test_read_back_matches_the_example_and_does_not_repeat_files():
    steer = rule_parser(SAID)
    assert (
        read_back_text(steer) == "I'll tell it: Use Postgres, not SQLite, in db.py. OK?"
    )
    other = Steer(action="redirect", text="Add an index", files=["schema.sql"])
    assert read_back_text(other) == "I'll tell it: Add an index in schema.sql. OK?"
    assert instruction_text(steer).startswith(
        "Change of plan from your human: Use Postgres"
    )


@pytest.mark.parametrize(
    "reply", ["yes", "Yes please", "OK", "okay go", "sure", "go ahead", True]
)
def test_yes(reply):
    assert is_yes(reply)


@pytest.mark.parametrize("reply", ["no", "wait", "not yet", "", "yesterday", False])
def test_not_yes(reply):
    assert not is_yes(reply)


@pytest.fixture
async def client():
    app = daemon.create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://daemon"
        ) as c:
            await c.post(
                "/sessions/A/status",
                json={
                    "agent": "claude-code",
                    "summary": "Writing db.py with SQLite",
                    "step": "coding",
                },
            )
            await c.post(
                "/sessions/B/status",
                json={"agent": "gemini-cli", "summary": "Docs", "step": "docs"},
            )
            yield c


async def wait_for_status(client, thread_id, status, timeout_s=3.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        flow = (await client.get(f"/steering/{thread_id}")).json()
        if flow["status"] == status:
            return flow
        await asyncio.sleep(0.02)
    raise AssertionError(f"flow never reached {status}: {flow}")


async def test_yes_delivers_to_that_agent_and_logs_what_it_did_next(client):
    flow = (
        await client.post("/steering", json={"utterance": SAID, "session_id": "A"})
    ).json()
    assert flow["status"] == "awaiting_confirmation"
    assert flow["read_back"] == "I'll tell it: Use Postgres, not SQLite, in db.py. OK?"
    assert flow["waiting"] == [{"read_back": flow["read_back"]}]
    # Nothing reaches the agent before the yes.
    assert (
        await client.post("/sessions/A/guidance", json={"agent": "claude-code"})
    ).json()["instructions"] == []

    confirmed = (
        await client.post(
            f"/steering/{flow['thread_id']}/confirm", json={"reply": "yes"}
        )
    ).json()
    assert confirmed["status"] == "delivered"

    picked = (
        await client.post("/sessions/A/guidance", json={"agent": "claude-code"})
    ).json()
    other = (
        await client.post("/sessions/B/guidance", json={"agent": "gemini-cli"})
    ).json()
    assert picked["instructions"] == [confirmed["instruction"]]
    assert "Use Postgres, not SQLite" in confirmed["instruction"]
    assert other["instructions"] == []

    await client.post(
        "/sessions/A/status",
        json={
            "agent": "claude-code",
            "summary": "Switched db.py to Postgres",
            "step": "coding",
        },
    )
    done = await wait_for_status(client, flow["thread_id"], "done")
    assert done["outcome"] == "report_status: [coding] Switched db.py to Postgres"


async def test_no_cancels_and_nothing_is_delivered(client):
    flow = (
        await client.post(
            "/steering", json={"utterance": "Pause after the tests", "agent": "gemini"}
        )
    ).json()
    assert flow["session_id"] == "B" and flow["read_back"].startswith(
        "I'll tell it to pause"
    )

    reply = (
        await client.post(
            f"/steering/{flow['thread_id']}/confirm", json={"reply": "no"}
        )
    ).json()

    assert reply["status"] == "cancelled"
    assert (
        await client.post("/sessions/B/guidance", json={"agent": "gemini-cli"})
    ).json()["instructions"] == []
    again = await client.post(
        f"/steering/{flow['thread_id']}/confirm", json={"reply": "yes"}
    )
    assert again.status_code == 409


async def test_steering_needs_a_known_session(client):
    assert (
        await client.post("/steering", json={"utterance": "x", "session_id": "nope"})
    ).status_code == 404
    assert (
        await client.post("/steering", json={"utterance": "x", "agent": "codex"})
    ).status_code == 404
    assert (
        await client.post("/steering/unknown/confirm", json={"reply": "yes"})
    ).status_code == 404


def start_daemon(port: int, db: str) -> subprocess.Popen:
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "GEMINI"))
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "pairline.daemon:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=REPO_ROOT,
        env={**env, "PAIRLINE_DB": db, "PAIRLINE_STEER_PARSER": "rules"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).is_success:
                return proc
        except httpx.TransportError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("daemon did not start")


def test_a_flow_waiting_for_yes_survives_a_daemon_kill(tmp_path):
    """Kill -9 the daemon while it waits for your yes; restart; resume."""
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url, db = f"http://127.0.0.1:{port}", str(tmp_path / "steering.sqlite")

    first = start_daemon(port, db)
    try:
        httpx.post(
            f"{url}/sessions/A/status",
            json={"agent": "claude-code", "summary": "SQLite", "step": "coding"},
        )
        flow = httpx.post(f"{url}/steering", json={"utterance": SAID}).json()
        assert flow["status"] == "awaiting_confirmation"
    finally:
        first.send_signal(signal.SIGKILL)  # no clean shutdown
        first.wait(timeout=10)

    second = start_daemon(port, db)
    try:
        waiting = httpx.get(f"{url}/steering/{flow['thread_id']}").json()
        assert waiting["status"] == "awaiting_confirmation"  # restored from SQLite

        resumed = httpx.post(
            f"{url}/steering/{flow['thread_id']}/confirm", json={"reply": "yes"}
        ).json()
        assert resumed["status"] == "delivered"

        # The agent reconnects after the restart and picks it up.
        picked = httpx.post(
            f"{url}/sessions/A/guidance", json={"agent": "claude-code"}
        ).json()
        assert picked["instructions"] == [resumed["instruction"]]
        agent = next(s for s in httpx.get(f"{url}/sessions").json() if s["id"] == "A")[
            "agent"
        ]
        assert agent == "claude-code"
    finally:
        second.terminate()
        second.wait(timeout=10)


def jpeg_b64() -> str:
    import base64
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(out, format="JPEG")
    return base64.b64encode(out.getvalue()).decode()


async def test_a_picture_shown_on_the_call_goes_with_the_instruction(client, tmp_path):
    frame = {
        "jpeg_b64": jpeg_b64(),
        "description": "A page titled My Notes with an Add button.",
        "source": "camera",
    }
    flow = (
        await client.post(
            "/steering",
            json={
                "utterance": "Make the page look like this",
                "session_id": "A",
                "frame": frame,
            },
        )
    ).json()
    assert (
        flow["read_back"]
        == "I'll tell it: Make the page look like this, with the picture from your camera. OK?"
    )
    saved = flow["attachment"]["path"]
    assert Path(saved).read_bytes()[:2] == b"\xff\xd8"
    assert saved.startswith(str(tmp_path))  # next to the steering database

    await client.post(f"/steering/{flow['thread_id']}/confirm", json={"reply": "yes"})
    [instruction] = (
        await client.post("/sessions/A/guidance", json={"agent": "claude-code"})
    ).json()["instructions"]
    assert f"Reference picture from your human's camera: {saved}" in instruction
    assert "What it shows: A page titled My Notes with an Add button." in instruction


@pytest.mark.parametrize(
    "frame",
    [
        {"jpeg_b64": "not base64!!", "description": "x"},
        {"jpeg_b64": "aGVsbG8=", "description": "x"},  # base64, but not a JPEG
        {"jpeg_b64": "", "description": "x", "source": "microscope"},
    ],
    ids=["bad-base64", "not-a-jpeg", "bad-source"],
)
async def test_bad_frames_are_rejected(client, frame):
    reply = await client.post(
        "/steering", json={"utterance": "Like this", "session_id": "A", "frame": frame}
    )
    assert reply.status_code == 422


async def test_the_pickup_call_itself_is_not_logged_as_the_outcome(client):
    flow = (
        await client.post("/steering", json={"utterance": SAID, "session_id": "A"})
    ).json()
    await client.post(f"/steering/{flow['thread_id']}/confirm", json={"reply": "yes"})
    await client.post("/sessions/A/guidance", json={"agent": "claude-code"})
    store = client._transport.app.state.store
    store.sessions["A"].record_action(
        "transcript", "mcp__pairline__get_guidance", source="transcript"
    )
    store.sessions["A"].record_action("transcript", "Edit: db.py", source="transcript")
    done = await wait_for_status(client, flow["thread_id"], "done")
    assert done["outcome"] == "transcript: Edit: db.py"
