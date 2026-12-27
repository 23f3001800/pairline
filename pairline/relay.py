"""Pairline relay: lets the call agent reach the daemon on your laptop from anywhere.

    laptop: daemon ──(outbound WebSocket /daemon, daemon token)──► relay
    call agent ──(HTTPS, client token)──► relay ──(over that WebSocket)──► daemon

Nothing on the laptop listens on the internet: the daemon dials out, and the
relay forwards a fixed allowlist of requests (ALLOWED) down that socket.

Protocol: pairline/relay_protocol.py (requests and responses in parts, so
the same daemon code works with this relay and the AWS one). A daemon silent
for DEAD_AFTER_S is dropped; a new daemon connection replaces the old one.
The same thing on AWS: relay_aws/ (API Gateway WebSocket + Lambda + DynamoDB).

Tokens: the relay keeps only their SHA-256 hashes (env
PAIRLINE_RELAY_DAEMON_TOKEN_SHA256 and PAIRLINE_RELAY_CLIENT_TOKEN_SHA256).
Make a pair with:  uv run python -m pairline.relay tokens
Run locally:       uv run --env-file .env python -m pairline.relay serve
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import secrets
import uuid
from dataclasses import dataclass, field

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from pairline.relay_protocol import (
    DEAD_AFTER_S,
    MAX_MESSAGE,
    Assembler,
    allowed,
    split,
    token_hash,
    token_ok,
)

logger = logging.getLogger("pairline.relay")

REQUEST_TIMEOUT_S = 30.0
MAX_BODY = 5 * 1024 * 1024  # a 3 MB camera frame, base64-encoded, fits


@dataclass
class Link:
    ws: WebSocket
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    assembler: Assembler = field(default_factory=Assembler)

    async def send(self, message: dict) -> None:
        await self.send_raw([json.dumps(message)])

    async def send_raw(self, texts: list[str]) -> None:
        async with self.send_lock:  # parts of one message stay together
            for text in texts:
                await self.ws.send_text(text)


def create_relay(
    daemon_token_sha256: str | None = None,
    client_token_sha256: str | None = None,
    dead_after_s: float = DEAD_AFTER_S,
    request_timeout_s: float = REQUEST_TIMEOUT_S,
    answer_pings: bool = True,  # tests turn this off to play a dead relay
) -> FastAPI:
    daemon_sha = daemon_token_sha256 or os.getenv("PAIRLINE_RELAY_DAEMON_TOKEN_SHA256")
    client_sha = client_token_sha256 or os.getenv("PAIRLINE_RELAY_CLIENT_TOKEN_SHA256")
    if not daemon_sha or not client_sha:
        raise RuntimeError(
            "relay token hashes not set: run python -m pairline.relay tokens"
        )

    app = FastAPI(
        title="Pairline relay", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.link = None
    app.state.connects = 0

    @app.websocket("/daemon")
    async def daemon_socket(ws: WebSocket) -> None:
        if not token_ok(ws.headers.get("authorization"), daemon_sha):
            logger.warning("daemon connection refused: bad token")
            await ws.close(code=1008, reason="bad token")
            return
        await ws.accept()
        old, link = app.state.link, Link(ws)
        app.state.link = link
        app.state.connects += 1
        logger.info("daemon connected (connection %d)", app.state.connects)
        if old is not None:
            with contextlib.suppress(Exception):
                await old.send({"type": "replaced"})
                await old.ws.close(code=4000, reason="replaced by a new connection")
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(ws.receive_text(), dead_after_s)
                except TimeoutError:
                    logger.warning(
                        "daemon silent for %.0f s: dropping it", dead_after_s
                    )
                    await ws.close(code=4001, reason="heartbeat missed")
                    return
                message = json.loads(raw)
                if message.get("type") == "ping":
                    if answer_pings:
                        await link.send({"type": "pong"})
                elif message.get("type") == "response":
                    payload = link.assembler.add(message)
                    future = link.pending.get(message.get("id"))
                    if payload is not None and future is not None and not future.done():
                        future.set_result(payload)
        except (
            WebSocketDisconnect,
            RuntimeError,
            ValueError,  # bad JSON or bad part numbers
            KeyError,
        ) as err:
            logger.info("daemon disconnected: %s", type(err).__name__)
        finally:
            if app.state.link is link:
                app.state.link = None
            for future in link.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("daemon disconnected"))

    @app.get("/relay/status")
    async def status(request: Request):
        if not token_ok(request.headers.get("authorization"), client_sha):
            return JSONResponse({"detail": "bad token"}, 401)
        return {"daemon_connected": app.state.link is not None}

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def forward(path: str, request: Request):
        if not token_ok(request.headers.get("authorization"), client_sha):
            return JSONResponse({"detail": "bad token"}, 401)
        path = "/" + path
        if not allowed(request.method, path):
            return JSONResponse({"detail": "Not found"}, 404)
        body = None
        if request.method == "POST":
            raw = await request.body()
            if len(raw) > MAX_BODY:
                return JSONResponse({"detail": "body too large"}, 413)
            try:
                body = json.loads(raw or b"null")
            except json.JSONDecodeError:
                return JSONResponse({"detail": "body is not JSON"}, 400)
        link: Link | None = app.state.link
        if link is None:
            return JSONResponse(
                {"detail": "The laptop is not connected to the relay."}, 503
            )
        request_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        link.pending[request_id] = future
        try:
            await link.send_raw(
                split(
                    "request",
                    request_id,
                    {"method": request.method, "path": path, "body": body},
                )
            )
            reply = await asyncio.wait_for(future, request_timeout_s)
        except TimeoutError:
            return JSONResponse({"detail": "The laptop didn't answer in time."}, 504)
        except (ConnectionError, RuntimeError):
            return JSONResponse({"detail": "The laptop disconnected."}, 503)
        finally:
            link.pending.pop(request_id, None)
        return JSONResponse(reply.get("body"), int(reply.get("status", 502)))

    return app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m pairline.relay")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tokens", help="make a daemon token and a client token")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=7802)
    args = parser.parse_args()

    if args.cmd == "tokens":
        daemon, client = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        print("# laptop .env (daemon and call agent):")
        print(f"PAIRLINE_RELAY_TOKEN={daemon}")
        print(f"PAIRLINE_RELAY_CLIENT_TOKEN={client}")
        print("# relay only (hashes, not the tokens):")
        print(f"PAIRLINE_RELAY_DAEMON_TOKEN_SHA256={token_hash(daemon)}")
        print(f"PAIRLINE_RELAY_CLIENT_TOKEN_SHA256={token_hash(client)}")
        return

    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    uvicorn.run(create_relay(), host=args.host, port=args.port, ws_max_size=MAX_MESSAGE)


if __name__ == "__main__":
    main()
