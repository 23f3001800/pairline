"""Your agent calls you: rings, ring again, missed, answered, no double rings."""

import asyncio
import json

import httpx
import pytest

from pairline import daemon
from pairline.calls import MAX_REASON, CallBook

pytestmark = pytest.mark.anyio

FAST = {"ring_again_after_s": 0.15, "give_up_after_s": 0.15}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeRinger:
    def __init__(self, phones: int = 1, fail_first: bool = False) -> None:
        self.rings: list[tuple[str, str, int]] = []
        self.phones = phones
        self.fail_first = fail_first

    async def ring(self, call, kind, n) -> int:
        self.rings.append((call.id, kind, n))
        if self.fail_first and len(self.rings) == 1:
            raise RuntimeError("push service down")
        return self.phones


async def test_no_answer_rings_twice_a_minute_apart_then_missed():
    ringer = FakeRinger()
    book = CallBook(ringer, **FAST)
    call, new = book.start(
        "s1", "claude-code", "Need approval to drop a table", "high", "k1"
    )
    assert new and call.state == "ringing"

    await asyncio.sleep(0.05)
    assert ringer.rings == [(call.id, "ring", 1)]  # not again before the minute

    await asyncio.wait_for(book.wait(call), 2)
    assert call.state == "missed" and call.rings == 2
    await asyncio.sleep(0.01)
    assert [k for _, k, _ in ringer.rings] == ["ring", "ring", "missed"]


async def test_answering_stops_the_ringing():
    ringer = FakeRinger()
    book = CallBook(ringer, **FAST)
    call, _ = book.start("s1", "claude-code", "Stuck on a failing test", "normal", "k1")
    await asyncio.sleep(0.05)
    book.answer(call.id)
    await asyncio.sleep(0.4)
    assert call.state == "answered"
    assert ringer.rings == [(call.id, "ring", 1)]


async def test_one_key_never_rings_twice():
    ringer = FakeRinger()
    book = CallBook(ringer, **FAST)
    first, _ = book.start("s1", "a", "Need approval", "normal", "same-key")
    again, new = book.start("s1", "a", "Need approval", "normal", "same-key")
    # a different key but the same open request (an agent retrying by hand)
    twin, twin_new = book.start("s1", "a", "  need APPROVAL ", "normal", "other-key")
    await asyncio.sleep(0.05)
    assert again is first and twin is first and not new and not twin_new
    assert len(ringer.rings) == 1

    book.answer(first.id)
    later, later_new = book.start("s1", "a", "Need approval", "normal", "third-key")
    assert later_new and later is not first  # a new request after the answer rings


async def test_the_reason_is_masked_and_short_before_it_leaves_the_laptop():
    book = CallBook(FakeRinger(), **FAST)
    call, _ = book.start(
        "s1",
        "a",
        "Deploy with " + "AKIA" + "ABCDEFGHIJKLMNOP" + "? " + "x" * 400,
        "high",
        "k",
    )
    assert "AKIA" not in call.reason
    assert len(call.reason) == MAX_REASON
    book.answer(call.id)


async def test_a_failed_ring_does_not_stop_the_schedule():
    ringer = FakeRinger(fail_first=True)
    book = CallBook(ringer, **FAST)
    call, _ = book.start("s1", "a", "Help", "normal", "k")
    await asyncio.wait_for(book.wait(call), 2)
    assert call.state == "missed" and len(ringer.rings) == 3


# --- the daemon: waiting, pausing, resuming --------------------------------


@pytest.fixture
def app():
    return daemon.create_app(calls=CallBook(FakeRinger(), **FAST))


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://daemon"
    ) as c:
        yield c


async def call_human(client, key="k1", reason="Need approval to push"):
    return await client.post(
        "/sessions/A/call_human",
        json={"agent": "claude-code", "reason": reason, "idempotency_key": key},
    )


async def test_a_missed_call_keeps_the_agent_paused_until_you_call_back(app, client):
    reply = (await call_human(client)).json()
    assert reply["call"]["state"] == "missed"
    assert reply["paused"]["state"] == "missed"

    status = await client.post(
        "/sessions/A/status", json={"agent": "claude-code", "summary": "x", "step": "y"}
    )
    assert status.json()["paused"]["reason"] == "Need approval to push"

    # You call back from the missed-call notification: the call agent answers it.
    answered = await client.post(f"/calls/{reply['call']['id']}/answer")
    assert answered.json()["state"] == "answered"
    guidance = await client.post("/sessions/A/guidance", json={"agent": "claude-code"})
    assert guidance.json()["paused"] is None


async def test_call_human_waits_until_you_answer(app, client):
    task = asyncio.create_task(call_human(client))
    for _ in range(500):  # a broken call_human must fail, not hang
        if app.state.calls.calls:
            break
        await asyncio.sleep(0.01)
    call = next(iter(app.state.calls.calls.values()))
    sessions = (await client.get("/sessions")).json()
    assert sessions[0]["paused"]["state"] == "ringing"

    view = (await client.get(f"/calls/{call.id}")).json()
    assert view["reason"] == "Need approval to push"
    await client.post(f"/calls/{call.id}/answer")

    reply = (await task).json()
    assert reply["call"]["state"] == "answered" and reply["paused"] is None


async def test_a_retried_request_returns_the_same_call(app, client):
    first = (await call_human(client, key="same")).json()
    again = (await call_human(client, key="same")).json()
    assert again["call"]["id"] == first["call"]["id"] and again["repeat"]
    assert len(app.state.calls.ringer.rings) == 3  # ring, ring, missed: once


async def test_unknown_calls_and_bad_keys_are_rejected(client):
    assert (await client.get("/calls/0123456789ab")).status_code == 404
    assert (await client.post("/calls/0123456789ab/answer")).status_code == 404
    bad = await call_human(client, key="no spaces allowed")
    assert bad.status_code == 422


async def test_the_daemon_rings_through_the_call_server_once_per_ring():
    from pairline.call_server import create_app
    from pairline.push import MemoryPushStore, Sender, make_keys
    from pairline.relay_protocol import token_hash
    from pairline.ring import PushRinger

    sent = []
    store = MemoryPushStore()
    store.add(
        {
            "endpoint": "https://web.push.apple.com/QGx1",
            "keys": {"p256dh": "B" + "A" * 86, "auth": "A" * 22},
        }
    )
    private, _ = make_keys()
    server = create_app(
        token_hash("call-key"),
        ring_token_sha256=token_hash("ring"),
        push_store=store,
        sender=Sender(
            store, private, "https://example.com", send=lambda **k: sent.append(k)
        ),
    )
    ringer = PushRinger(
        "http://calls", "ring", transport=httpx.ASGITransport(app=server)
    )
    book = CallBook(ringer, **FAST)
    call, _ = book.start("s1", "claude-code", "Approve the migration?", "high", "k")
    await asyncio.wait_for(book.wait(call), 2)
    await asyncio.sleep(0.05)
    # the same ring sent again (a retry) is not delivered twice
    assert await ringer.ring(call, "ring", 1) == 0

    kinds = [json.loads(k["data"])["kind"] for k in sent]
    assert kinds == ["ring", "ring", "missed"] and call.delivered == 3
