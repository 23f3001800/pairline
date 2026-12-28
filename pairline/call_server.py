"""Token endpoint for the Pairline web app ("Call my agent").

    POST /api/token   Authorization: Bearer <call key>
      → {"server_url", "participant_token"} for a new room, one per call,
        with the Pairline voice agent dispatched into it by name
    GET  /api/health

The call key is yours: the app asks for it once and keeps it on the phone.
The server keeps only its SHA-256 (PAIRLINE_CALL_KEY_SHA256). Anyone with a
token can talk to your agents, so: per-IP limits on failed keys and on
tokens, tokens that only join their own room within 10 minutes, and CORS
limited to the app's origins (PAIRLINE_APP_ORIGINS, comma-separated).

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

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from livekit import api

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
) -> str:
    """A token that joins one room and brings the Pairline agent into it."""
    return (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_name(name)
        .with_ttl(ttl)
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


def create_app(
    call_key_sha256: str | None = None,
    origins: list[str] | None = None,
    clock=time.monotonic,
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

    app = FastAPI(
        title="Pairline call server", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["POST", "GET"],
        allow_headers=["authorization", "content-type"],
    )

    @app.get("/api/health")
    async def health() -> dict:
        return {"ok": True}

    @app.post("/api/token")
    async def token(request: Request):
        who = request.client.host if request.client else "?"
        if failed.full(who):
            return JSONResponse({"detail": "Too many wrong keys. Wait a minute."}, 429)
        if not token_ok(request.headers.get("authorization"), key_sha):
            failed.add(who)
            return JSONResponse({"detail": "Wrong call key."}, 401)
        if issued.full(who):
            return JSONResponse({"detail": "Too many calls. Wait a minute."}, 429)
        issued.add(who)
        url, key, secret = livekit_settings()
        room = f"pairline-{uuid.uuid4().hex[:12]}"
        jwt = call_token(key, secret, room, identity=f"you-{uuid.uuid4().hex[:8]}")
        return JSONResponse(
            {"server_url": url, "participant_token": jwt},
            headers={"Cache-Control": "no-store"},
        )

    return app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m pairline.call_server")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("key", help="make a call key and its hash")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=7803)
    args = parser.parse_args()
    if args.cmd == "key":
        key = secrets.token_urlsafe(18)
        print(f"call key (type it into the app once): {key}")
        print(f"PAIRLINE_CALL_KEY_SHA256={token_hash(key)}")
        return
    import uvicorn

    uvicorn.run(create_app(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
