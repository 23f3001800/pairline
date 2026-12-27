"""The relay and the daemon's outbound link, with real servers on random ports."""

import asyncio
import contextlib
import json

import httpx
import pytest
import uvicorn
import websockets

from pairline import daemon
from pairline.relay import create_relay
from pairline.relay_link import RelayLink, scrub, socket_url
from pairline.relay_protocol import MAX_MESSAGE, allowed, token_hash
from pairline.sessions import SessionStore
from pairline.sources import DaemonSource

pytestmark = pytest.mark.anyio

DAEMON_TOKEN = "daemon-token-for-tests"
CLIENT_TOKEN = "client-token-for-tests"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@contextlib.asynccontextmanager
async def serve(app, port: int = 0):
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", ws_max_size=MAX_MESSAGE
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    try:
        yield url
    finally:
        server.should_exit = True
        await task


def relay_app(**kwargs):
    return create_relay(token_hash(DAEMON_TOKEN), token_hash(CLIENT_TOKEN), **kwargs)


@contextlib.asynccontextmanager
async def laptop(relay_url: str, token: str = DAEMON_TOKEN, **kwargs):
    """A daemon with one session, linked to the relay."""
    store = SessionStore()
    session = store.get_or_create("s-1", "claude-code")
    session.cwd = "/home/someone/work/shop"
    session.transcript_path = "/home/someone/.claude/projects/x/s-1.jsonl"
    store.set_status("s-1", "claude-code", "Switching db.py to Postgres", "coding")
    app = daemon.create_app(store=store, parser=None)
    async with app.router.lifespan_context(app):
        link = RelayLink(app, relay_url, token, backoff_start_s=0.05, **kwargs)
        task = asyncio.create_task(link.run())
        try:
            yield link, store
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def client(relay_url: str, token: str = CLIENT_TOKEN) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=relay_url, headers={"Authorization": f"Bearer {token}"}, timeout=10
    )


async def wait_until(check, timeout_s: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while not await check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


async def connected(url: str) -> bool:
    async with client(url) as c:
        return (await c.get("/relay/status")).json()["daemon_connected"]


# --- plain functions ------------------------------------------------------


def test_allowlist():
    assert allowed("GET", "/sessions")
    assert allowed("GET", "/sessions/abc-123/diff")
    assert allowed("POST", "/steering/t1/confirm")
    assert not allowed("POST", "/questions/q1/answer")  # answering stays local
    assert not allowed("POST", "/sessions/s/instructions")  # raw instructions too
    assert not allowed("GET", "/sessions/../questions")
    assert not allowed("DELETE", "/sessions")


def test_scrub_drops_local_paths():
    body = [
        {"id": "s", "cwd": "/home/me/work/shop", "transcript_path": "/home/me/x.jsonl"}
    ]
    assert scrub(body) == [{"id": "s", "cwd": "shop"}]


def test_socket_url():
    assert socket_url("https://relay.example/") == "wss://relay.example/daemon"
    assert socket_url("http://127.0.0.1:7802") == "ws://127.0.0.1:7802/daemon"


def test_relay_needs_token_hashes(monkeypatch):
    monkeypatch.delenv("PAIRLINE_RELAY_DAEMON_TOKEN_SHA256", raising=False)
    with pytest.raises(RuntimeError):
        create_relay(None, token_hash(CLIENT_TOKEN))


# --- through the relay ----------------------------------------------------


async def test_call_agent_reads_sessions_through_the_relay():
    async with serve(relay_app()) as url, laptop(url) as (link, _):
        await asyncio.wait_for(link.connected.wait(), 5)
        source = DaemonSource(url, token=CLIENT_TOKEN)
        sessions = await source.sessions()
        assert sessions[0]["status"]["summary"] == "Switching db.py to Postgres"
        assert sessions[0]["cwd"] == "shop"  # scrubbed before it left
        assert "transcript_path" not in sessions[0]
        assert "/home/someone" not in json.dumps(sessions)


async def test_steering_through_the_relay_reaches_the_agent():
    async with serve(relay_app()) as url, laptop(url) as (link, store):
        await asyncio.wait_for(link.connected.wait(), 5)
        source = DaemonSource(url, token=CLIENT_TOKEN)
        flow = await source.steer("tell it to use Postgres, not SQLite")
        assert "Postgres" in flow["read_back"]
        done = await source.confirm(flow["thread_id"], "Yes")
        assert done["status"] == "delivered"
        assert "Postgres" in store.sessions["s-1"].instructions[0]["text"]


async def test_bad_client_token_is_refused():
    async with serve(relay_app()) as url, laptop(url) as (link, _):
        await asyncio.wait_for(link.connected.wait(), 5)
        async with client(url, "wrong") as c:
            assert (await c.get("/sessions")).status_code == 401
        async with httpx.AsyncClient(base_url=url) as c:  # no token at all
            assert (await c.get("/sessions")).status_code == 401


async def test_paths_off_the_allowlist_are_not_forwarded():
    async with serve(relay_app()) as url, laptop(url) as (link, store):
        await asyncio.wait_for(link.connected.wait(), 5)
        async with client(url) as c:
            r = await c.post("/sessions/s-1/instructions", json={"text": "rm -rf /"})
            assert r.status_code == 404
            assert (await c.get("/questions")).status_code == 404
        assert store.sessions["s-1"].instructions == []
        assert link.forwarded == 0


async def test_daemon_refuses_off_list_requests_even_from_the_relay():
    """Second lock: a compromised relay still can't reach other daemon routes."""
    app = daemon.create_app(store=SessionStore())
    async with app.router.lifespan_context(app):
        link = RelayLink(app, "http://unused", "t")
        sent = []

        async def send(message):
            sent.append(message)

        await link._answer(
            "1", {"method": "POST", "path": "/questions/q/answer", "body": {}}, send
        )
        reply = json.loads(json.loads(sent[0][0])["data"])
        assert reply == {"status": 404, "body": {"detail": "Not found"}}
        assert link.refused == 1


async def test_bad_daemon_token_never_connects():
    async with serve(relay_app()) as url, laptop(url, token="wrong") as (link, _):
        await asyncio.sleep(0.5)
        assert link.connects == 0 and not await connected(url)
        async with client(url) as c:
            r = await c.get("/sessions")
            assert r.status_code == 503 and "not connected" in r.json()["detail"]


async def test_link_reconnects_after_the_relay_restarts():
    async with serve(relay_app()) as url:
        port = int(url.rsplit(":", 1)[1])
        async with laptop(url) as (link, _):
            await asyncio.wait_for(link.connected.wait(), 5)
            await asyncio.sleep(0)  # (served by the relay that is about to stop)
        # relay stops here
    async with laptop(url) as (link, _):
        await asyncio.sleep(0.3)  # relay down: the link keeps retrying
        assert link.connects == 0
        async with serve(relay_app(), port) as url2:
            await wait_until(lambda: connected(url2))
            assert (await DaemonSource(url2, token=CLIENT_TOKEN).sessions())[0][
                "id"
            ] == "s-1"


async def test_link_reconnects_when_the_relay_goes_away_mid_link():
    async with serve(relay_app()) as url:
        port = int(url.rsplit(":", 1)[1])
    # a relay on a known port, stopped and started under a running link
    async with laptop(f"http://127.0.0.1:{port}") as (link, _):
        async with serve(relay_app(), port):
            await asyncio.wait_for(link.connected.wait(), 5)
        await wait_until(lambda: asyncio.sleep(0, result=not link.connected.is_set()))
        async with serve(relay_app(), port) as url:
            await wait_until(lambda: connected(url))
        assert link.connects == 2


async def test_relay_drops_a_silent_daemon():
    async with serve(relay_app(dead_after_s=0.3)) as url:
        async with websockets.connect(
            socket_url(url),
            additional_headers={"Authorization": f"Bearer {DAEMON_TOKEN}"},
        ) as ws:
            assert await connected(url)
            with pytest.raises(websockets.ConnectionClosed) as closed:
                await asyncio.wait_for(ws.recv(), 2)  # we never ping
            assert closed.value.rcvd.code == 4001
        assert not await connected(url)


async def test_link_drops_a_relay_that_stops_answering_pings():
    async with (
        serve(relay_app(answer_pings=False)) as url,
        laptop(url, heartbeat_s=0.1, dead_after_s=0.3) as (link, _),
    ):
        await wait_until(lambda: asyncio.sleep(0, result=link.connects >= 2))


async def test_a_new_daemon_connection_replaces_the_old_one():
    async with serve(relay_app()) as url, laptop(url) as (first, _):
        await asyncio.wait_for(first.connected.wait(), 5)
        async with laptop(url) as (second, _):
            await asyncio.wait_for(second.connected.wait(), 5)
            sessions = await DaemonSource(url, token=CLIENT_TOKEN).sessions()
            assert sessions[0]["id"] == "s-1"


# --- the parts protocol (also used by the AWS relay) ----------------------


def test_split_and_assemble_round_trip_in_any_order():
    from pairline.relay_protocol import PART_CHARS, Assembler, split

    payload = {"method": "POST", "path": "/steering", "body": {"x": "é" * 60_000}}
    texts = split("request", "r1", payload)
    assert len(texts) > 2 and all(len(t.encode()) < 32_000 * 2 for t in texts)
    assert all(len(json.loads(t)["data"]) <= PART_CHARS for t in texts)
    assembler = Assembler()
    parts = [json.loads(t) for t in reversed(texts)]
    assert [assembler.add(p) for p in parts[:-1]] == [None] * (len(parts) - 1)
    assert assembler.add(parts[-1]) == payload


def test_assembler_rejects_bad_part_numbers():
    from pairline.relay_protocol import Assembler

    with pytest.raises(ValueError):
        Assembler().add({"id": "x", "part": 5, "parts": 2, "data": ""})
    with pytest.raises(ValueError):
        Assembler().add({"id": "x", "part": 0, "parts": 10_000, "data": ""})


async def test_a_camera_frame_goes_through_the_relay_in_parts():
    import base64
    import io

    from PIL import Image

    noisy = Image.effect_noise((1400, 1000), 120).convert("RGB")
    out = io.BytesIO()
    noisy.save(out, "JPEG", quality=95)
    jpeg = out.getvalue()
    assert len(jpeg) > 500_000  # many parts
    frame = {
        "jpeg_b64": base64.b64encode(jpeg).decode(),
        "description": "a sketch",
        "source": "camera",
    }
    async with serve(relay_app()) as url, laptop(url) as (link, _):
        await asyncio.wait_for(link.connected.wait(), 5)
        source = DaemonSource(url, token=CLIENT_TOKEN)
        flow = await source.steer("make it look like this", None, frame)
        assert "picture" in flow["read_back"]
        saved = flow["attachment"]["path"]
        from pathlib import Path

        assert Path(saved).read_bytes() == jpeg


async def test_a_replaced_daemon_backs_off_instead_of_fighting():
    async with serve(relay_app()) as url, laptop(url) as (first, _):
        await asyncio.wait_for(first.connected.wait(), 5)
        async with laptop(url) as (second, _):
            await asyncio.wait_for(second.connected.wait(), 5)
            await asyncio.sleep(0.5)
            assert first.connects == 1  # it did not reconnect and kick the second
            assert await connected(url)


async def test_link_survives_junk_from_the_relay():
    """An empty or non-JSON message (API Gateway once sent one) is skipped."""
    from fastapi import FastAPI, WebSocket

    junk = FastAPI()

    @junk.websocket("/daemon")
    async def socket(ws: WebSocket):
        await ws.accept()
        await ws.send_text("")
        await ws.send_text("[1, 2]")
        await ws.send_text("not json")
        while True:
            message = json.loads(await ws.receive_text())
            if message["type"] == "ping":
                await ws.send_text('{"type":"pong"}')

    async with serve(junk) as url, laptop(url, heartbeat_s=0.1) as (link, _):
        await asyncio.wait_for(link.connected.wait(), 5)
        await asyncio.sleep(0.5)
        assert link.connected.is_set() and link.connects == 1
