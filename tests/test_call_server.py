"""The web app's token endpoint: call key, limits, and what the token allows."""

import json

import httpx
import pytest
from livekit import api

from pairline.call_server import FAILED_PER_MIN, TOKENS_PER_MIN, create_app
from pairline.relay_protocol import token_hash

pytestmark = pytest.mark.anyio

KEY = "my-call-key"
APP = "http://localhost:3000"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def livekit_env(monkeypatch):
    monkeypatch.setenv("PAIRLINE_LIVEKIT_URL", "ws://127.0.0.1:7880")
    monkeypatch.setenv("PAIRLINE_LIVEKIT_API_KEY", "devkey")
    monkeypatch.setenv(
        "PAIRLINE_LIVEKIT_API_SECRET", "secret-secret-secret-secret-1234"
    )


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def client(clock=None) -> httpx.AsyncClient:
    app = create_app(token_hash(KEY), [APP], **({"clock": clock} if clock else {}))
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    )


def auth(key=KEY) -> dict:
    return {"Authorization": f"Bearer {key}"}


def decode(token: str):
    verifier = api.TokenVerifier("devkey", "secret-secret-secret-secret-1234")
    return verifier.verify(token)


async def test_a_token_for_a_new_room_with_the_pairline_agent():
    async with client() as c:
        first = (await c.post("/api/token", headers=auth())).json()
        second = (await c.post("/api/token", headers=auth())).json()
    assert first["server_url"] == "ws://127.0.0.1:7880"
    claims = decode(first["participant_token"])
    assert claims.video.room.startswith("pairline-") and claims.video.room_join
    assert claims.video.can_publish and claims.video.can_subscribe
    assert not claims.video.room_admin and not claims.video.room_create
    assert [a.agent_name for a in claims.room_config.agents] == ["pairline"]
    assert decode(second["participant_token"]).video.room != claims.video.room


async def test_wrong_or_missing_key_is_refused():
    async with client() as c:
        assert (await c.post("/api/token", headers=auth("nope"))).status_code == 401
        assert (await c.post("/api/token")).status_code == 401


async def test_guessing_keys_is_slowed_down():
    clock = Clock()
    async with client(clock) as c:
        for _ in range(FAILED_PER_MIN):
            await c.post("/api/token", headers=auth("guess"))
        # even the right key waits now: no way to tell a hit from a block
        assert (await c.post("/api/token", headers=auth())).status_code == 429
        clock.t += 61
        assert (await c.post("/api/token", headers=auth())).status_code == 200


async def test_tokens_per_minute_are_limited():
    clock = Clock()
    async with client(clock) as c:
        for _ in range(TOKENS_PER_MIN):
            assert (await c.post("/api/token", headers=auth())).status_code == 200
        assert (await c.post("/api/token", headers=auth())).status_code == 429


async def test_only_the_apps_origin_may_call_it_from_a_browser():
    async with client() as c:
        ok = await c.options(
            "/api/token",
            headers={
                "Origin": APP,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        evil = await c.options(
            "/api/token",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
    assert ok.headers["access-control-allow-origin"] == APP
    assert "access-control-allow-origin" not in evil.headers


# --- ringing: push subscriptions and /api/ring ------------------------------

from pairline.push import MemoryPushStore, Sender, make_keys

RING = "ring-token"
SUB = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
    "keys": {"p256dh": "B" + "A" * 86, "auth": "A" * 22},
}


class FakeSend:
    def __init__(self, fail_with: int | None = None) -> None:
        self.sent: list[dict] = []
        self.fail_with = fail_with

    def __call__(self, **kwargs):
        from pywebpush import WebPushException

        if self.fail_with:
            response = httpx.Response(self.fail_with)
            raise WebPushException("push failed", response=response)
        self.sent.append(kwargs)


def ring_client(send: FakeSend, store: MemoryPushStore | None = None):
    store = store or MemoryPushStore()
    private, public = make_keys()
    app = create_app(
        token_hash(KEY),
        [APP],
        ring_token_sha256=token_hash(RING),
        push_store=store,
        sender=Sender(store, private, "https://example.com", send=send),
        vapid_public_key=public,
    )
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    )


def ring_body(**overrides) -> dict:
    body = {
        "key": "c0ffee000001:ring:1",
        "call_id": "c0ffee000001",
        "kind": "ring",
        "ring": 1,
        "agent": "claude-code",
        "reason": "Approve pushing to main?",
        "urgency": "high",
    }
    return body | overrides


async def test_a_phone_subscribes_and_gets_rung_once_per_key():
    send = FakeSend()
    async with ring_client(send) as c:
        key = (await c.get("/api/push/key")).json()["public_key"]
        assert len(key) == 87  # an uncompressed P-256 point, base64url
        assert (await c.post("/api/push/subscribe", json=SUB, headers=auth())).json()
        first = await c.post("/api/ring", json=ring_body(), headers=auth(RING))
        again = await c.post("/api/ring", json=ring_body(), headers=auth(RING))
        second_ring = await c.post(
            "/api/ring",
            json=ring_body(key="c0ffee000001:ring:2", ring=2),
            headers=auth(RING),
        )
    assert first.json() == {"sent": 1, "duplicate": False}
    assert again.json() == {"sent": 0, "duplicate": True}
    assert second_ring.json()["sent"] == 1
    assert len(send.sent) == 2
    message = json.loads(send.sent[0]["data"])
    assert message["reason"] == "Approve pushing to main?" and "key" not in message
    assert send.sent[0]["ttl"] == 60 and send.sent[0]["headers"]["Urgency"] == "high"


async def test_only_known_push_services_and_the_call_key_may_subscribe():
    async with ring_client(FakeSend()) as c:
        evil = SUB | {"endpoint": "https://169.254.169.254/latest/meta-data"}
        plain = SUB | {"endpoint": "http://fcm.googleapis.com/fcm/send/x"}
        assert (
            await c.post("/api/push/subscribe", json=evil, headers=auth())
        ).status_code == 422
        assert (
            await c.post("/api/push/subscribe", json=plain, headers=auth())
        ).status_code == 422
        assert (
            await c.post("/api/push/subscribe", json=SUB, headers=auth("no"))
        ).status_code == 401


async def test_ringing_needs_the_ring_token_not_the_call_key():
    async with ring_client(FakeSend()) as c:
        assert (
            await c.post("/api/ring", json=ring_body(), headers=auth())
        ).status_code == 401
        assert (await c.post("/api/ring", json=ring_body())).status_code == 401
        bad = await c.post("/api/ring", json=ring_body(call_id="x"), headers=auth(RING))
        assert bad.status_code == 422


async def test_a_gone_subscription_is_dropped():
    store = MemoryPushStore()
    store.add(SUB)
    async with ring_client(FakeSend(fail_with=410), store) as c:
        reply = await c.post("/api/ring", json=ring_body(), headers=auth(RING))
    assert reply.json()["sent"] == 0 and store.subscriptions() == []


async def test_answering_a_call_puts_its_id_in_the_token():
    async with client() as c:
        reply = await c.post(
            "/api/token", json={"call_id": "c0ffee000001"}, headers=auth()
        )
        bad = await c.post("/api/token", json={"call_id": "../etc"}, headers=auth())
    claims = decode(reply.json()["participant_token"])
    assert claims.attributes == {"pairline.call_id": "c0ffee000001"}
    assert bad.status_code == 422
