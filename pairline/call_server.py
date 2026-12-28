"""Token endpoint for the Pairline web app ("Call my agent").

    POST /api/token   Authorization: Bearer <call key>
      → {"server_url", "participant_token"} for a new room, one per call,
        with the Pairline voice agent dispatched into it by name
    GET  /api/health
    GET  /api/push/key            the VAPID public key (for the app to subscribe)
    POST /api/push/subscribe      Bearer <call key>: this phone may be rung
    POST /api/ring                Bearer <ring token>, from the daemon: ring
                                  every subscribed phone (Web Push), once per key

The call key is yours: the app asks for it once and keeps it on the phone.
The server keeps only its SHA-256 (PAIRLINE_CALL_KEY_SHA256). Anyone with a
token can talk to your agents, so: per-IP limits on failed keys and on
tokens, tokens that only join their own room within 10 minutes, and CORS
limited to the app's origins (PAIRLINE_APP_ORIGINS, comma-separated).

Ringing (pairline/push.py): PAIRLINE_VAPID_PRIVATE_KEY / _PUBLIC_KEY, the
daemon's ring token as PAIRLINE_RING_TOKEN_SHA256, PAIRLINE_VAPID_SUBJECT
(an https URL or mailto: for the push services), subscriptions kept in
PAIRLINE_PUSH_FILE (default ~/.pairline/push.json).

LiveKit: PAIRLINE_LIVEKIT_URL / _API_KEY / _API_SECRET, falling back to
LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET.

    uv run python -m pairline.call_server key        # make a call key and its hash
    uv run --env-file .env python -m pairline.call_server serve
"""

from __future__ import annotations

import argparse
import os
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from livekit import api
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from pairline.push import FilePushStore, PushStore, Sender, host_allowed
from pairline.relay_protocol import token_hash, token_ok

AGENT_NAME = os.getenv("PAIRLINE_AGENT_NAME", "pairline")
TOKEN_TTL = timedelta(minutes=10)
FAILED_PER_MIN = 5
TOKENS_PER_MIN = 20


def livekit_settings() -> tuple[str, str, str]:
    def get(name: str) -> str:
        value = os.getenv(f"PAIRLINE_{name}") or os.getenv(name)
        if not value:
            raise RuntimeError(f"{name} is not set")
        return value

    return get("LIVEKIT_URL"), get("LIVEKIT_API_KEY"), get("LIVEKIT_API_SECRET")


def call_token(
    key: str,
    secret: str,
    room: str,
    identity: str,
    name: str = "You",
    agent_name: str = AGENT_NAME,
    ttl: timedelta = TOKEN_TTL,
    call_id: str | None = None,
) -> str:
    """A token that joins one room and brings the Pairline agent into it.

    call_id: you are answering that call from your agent; the call agent
    reads it from your participant attributes and opens with its reason.
    """
    return (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_name(name)
        .with_ttl(ttl)
        .with_attributes({"pairline.call_id": call_id} if call_id else {})
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .with_room_config(
            api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=agent_name)])
        )
        .to_jwt()
    )


CallId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{12}$")]
Short = Annotated[str, StringConstraints(min_length=1, max_length=300)]


class TokenIn(BaseModel):
    call_id: CallId | None = None


class SubscriptionKeys(BaseModel):
    p256dh: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{80,100}=*$")]
    auth: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{16,30}=*$")]


class SubscriptionIn(BaseModel):
    endpoint: Annotated[str, StringConstraints(max_length=1000)]
    keys: SubscriptionKeys


class RingIn(BaseModel):
    key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,120}$")]
    call_id: CallId
    kind: Literal["ring", "missed"]
    ring: int = Field(ge=1, le=10)
    agent: Annotated[str, StringConstraints(max_length=64)]
    reason: Short
    urgency: Literal["low", "normal", "high"] = "normal"


class RateLimit:
    def __init__(self, per_minute: int, clock=time.monotonic) -> None:
        self.per_minute = per_minute
        self.clock = clock
        self.hits: dict[str, deque] = defaultdict(deque)

    def full(self, who: str) -> bool:
        now, hits = self.clock(), self.hits[who]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if not hits:  # forget quiet callers, so memory doesn't grow per IP
            del self.hits[who]
            return False
        return len(hits) >= self.per_minute

    def add(self, who: str) -> None:
        self.hits[who].append(self.clock())


def push_settings() -> tuple[str | None, str | None, str]:
    return (
        os.getenv("PAIRLINE_VAPID_PRIVATE_KEY"),
        os.getenv("PAIRLINE_VAPID_PUBLIC_KEY"),
        os.getenv("PAIRLINE_VAPID_SUBJECT", "https://github.com/23f3001800/pairline"),
    )


def create_app(
    call_key_sha256: str | None = None,
    origins: list[str] | None = None,
    clock=time.monotonic,
    ring_token_sha256: str | None = None,
    push_store: PushStore | None = None,
    sender: Sender | None = None,
    vapid_public_key: str | None = None,
    push_hosts: tuple[str, ...] | None = None,
) -> FastAPI:
    key_sha = call_key_sha256 or os.getenv("PAIRLINE_CALL_KEY_SHA256")
    if not key_sha:
        raise RuntimeError(
            "PAIRLINE_CALL_KEY_SHA256 not set: run python -m pairline.call_server key"
        )
    if origins is None:
        origins = [
            o.strip()
            for o in os.getenv("PAIRLINE_APP_ORIGINS", "http://localhost:3000").split(
                ","
            )
            if o.strip()
        ]
    failed, issued = RateLimit(FAILED_PER_MIN, clock), RateLimit(TOKENS_PER_MIN, clock)
    ring_sha = ring_token_sha256 or os.getenv("PAIRLINE_RING_TOKEN_SHA256")
    private, public, subject = push_settings()
    public = vapid_public_key or public
    store = push_store or FilePushStore(
        Path(os.getenv("PAIRLINE_PUSH_FILE", Path.home() / ".pairline" / "push.json"))
    )
    if sender is None and private:
        sender = Sender(store, private, subject)
    hosts_ok = (
        (lambda url: host_allowed(url, push_hosts)) if push_hosts else host_allowed
    )

    def check_call_key(request: Request) -> JSONResponse | None:
        who = request.client.host if request.client else "?"
        if failed.full(who):
            return JSONResponse({"detail": "Too many wrong keys. Wait a minute."}, 429)
        if not token_ok(request.headers.get("authorization"), key_sha):
            failed.add(who)
            return JSONResponse({"detail": "Wrong call key."}, 401)
        return None

    async def body_as(model, request: Request):
        try:
            raw = await request.body()
            return model.model_validate_json(raw or b"{}"), None
        except ValidationError:
            return None, JSONResponse({"detail": "Bad request body."}, 422)

    app = FastAPI(
        title="Pairline call server", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["POST", "GET"],  # /api/ring is server to server: no CORS use
        allow_headers=["authorization", "content-type"],
    )

    @app.get("/api/health")
    async def health() -> dict:
        return {"ok": True}

    @app.post("/api/token")
    async def token(request: Request):
        who = request.client.host if request.client else "?"
        if refused := check_call_key(request):
            return refused
        body, bad = await body_as(TokenIn, request)
        if bad:
            return bad
        if issued.full(who):
            return JSONResponse({"detail": "Too many calls. Wait a minute."}, 429)
        issued.add(who)
        url, key, secret = livekit_settings()
        room = f"pairline-{uuid.uuid4().hex[:12]}"
        jwt = call_token(
            key,
            secret,
            room,
            identity=f"you-{uuid.uuid4().hex[:8]}",
            call_id=body.call_id,
        )
        return JSONResponse(
            {"server_url": url, "participant_token": jwt},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/push/key")
    async def push_key():
        if not public or sender is None:
            return JSONResponse({"detail": "Ringing isn't set up."}, 503)
        return {"public_key": public}

    @app.post("/api/push/subscribe")
    async def subscribe(request: Request):
        if refused := check_call_key(request):
            return refused
        body, bad = await body_as(SubscriptionIn, request)
        if bad:
            return bad
        if not hosts_ok(body.endpoint):
            return JSONResponse({"detail": "Not a known push service."}, 422)
        store.add(body.model_dump())
        return {"subscribed": True}

    @app.post("/api/ring")
    async def ring(request: Request):
        if not ring_sha or not token_ok(request.headers.get("authorization"), ring_sha):
            return JSONResponse({"detail": "Wrong ring token."}, 401)
        body, bad = await body_as(RingIn, request)
        if bad:
            return bad
        if sender is None:
            return JSONResponse({"detail": "Ringing isn't set up."}, 503)
        if not store.claim(body.key):
            return {"sent": 0, "duplicate": True}
        message = body.model_dump(exclude={"key"})
        # A ring is useless after a minute; a missed-call note keeps a day.
        ttl = 60 if body.kind == "ring" else 24 * 3600
        sent = await sender.send_all(
            message, ttl, "high" if body.kind == "ring" else "normal"
        )
        return {"sent": sent, "duplicate": False}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m pairline.call_server")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("key", help="make a call key and its hash")
    sub.add_parser("ring-token", help="make the daemon's ring token and its hash")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=7803)
    args = parser.parse_args()
    if args.cmd == "key":
        key = secrets.token_urlsafe(18)
        print(f"call key (type it into the app once): {key}")
        print(f"PAIRLINE_CALL_KEY_SHA256={token_hash(key)}")
        return
    if args.cmd == "ring-token":
        token = secrets.token_urlsafe(32)
        print(f"PAIRLINE_RING_TOKEN={token}            # the daemon's .env")
        print(f"PAIRLINE_RING_TOKEN_SHA256={token_hash(token)}  # the call server's")
        return
    import uvicorn

    uvicorn.run(create_app(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
