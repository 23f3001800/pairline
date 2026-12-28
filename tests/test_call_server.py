"""The web app's token endpoint: call key, limits, and what the token allows."""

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
