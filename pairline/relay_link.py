"""The daemon's outbound link to the relay (see pairline/relay.py).

Started by the daemon when PAIRLINE_RELAY_URL and PAIRLINE_RELAY_TOKEN are
set. It dials wss://<relay>/daemon, sends a heartbeat, answers forwarded
requests by calling the daemon's own app in-process, and reconnects with
backoff when the link drops.

Before anything leaves the laptop: the request must be on the allowlist (the
relay checks too; this is the second lock), and local paths are scrubbed
from the reply (transcript paths dropped, working directory cut to its name).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from pathlib import PurePath

import httpx
import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

from pairline.relay import DEAD_AFTER_S, HEARTBEAT_S, MAX_MESSAGE, allowed

logger = logging.getLogger("pairline.relay_link")

BACKOFF_START_S = 1.0
BACKOFF_MAX_S = 30.0
STABLE_AFTER_S = 60.0  # a link that lasted this long resets the backoff


def socket_url(relay_url: str) -> str:
    """https://relay.example → wss://relay.example/daemon"""
    url = relay_url.rstrip("/")
    if url.startswith("https://"):
        url = "wss://" + url[len("https://") :]
    elif url.startswith("http://"):
        url = "ws://" + url[len("http://") :]
    return url + "/daemon"


def scrub(body):
    """Drop local paths from what the daemon returns."""
    if isinstance(body, list):
        return [scrub(item) for item in body]
    if isinstance(body, dict):
        out = {}
        for key, value in body.items():
            if key == "transcript_path":
                continue
            if key == "cwd" and isinstance(value, str):
                value = PurePath(value).name
            out[key] = scrub(value)
        return out
    return body


class RelayLink:
    def __init__(
        self,
        app,
        relay_url: str,
        token: str,
        heartbeat_s: float = HEARTBEAT_S,
        dead_after_s: float = DEAD_AFTER_S,
        backoff_start_s: float = BACKOFF_START_S,
        backoff_max_s: float = BACKOFF_MAX_S,
    ) -> None:
        self.url = socket_url(relay_url)
        self.token = token
        self.heartbeat_s = heartbeat_s
        self.dead_after_s = dead_after_s
        self.backoff_start_s = backoff_start_s
        self.backoff_max_s = backoff_max_s
        self.local = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://daemon", timeout=60
        )
        self.connected = asyncio.Event()
        self.connects = 0
        self.forwarded = 0
        self.refused = 0

    async def run(self) -> None:
        backoff = self.backoff_start_s
        while True:
            started = time.monotonic()
            try:
                async with (
                    websockets.connect(
                        self.url,
                        additional_headers={"Authorization": f"Bearer {self.token}"},
                        max_size=MAX_MESSAGE,
                        ping_interval=None,  # our own heartbeat, which API Gateway also passes
                        open_timeout=10,
                    ) as ws
                ):
                    self.connects += 1
                    logger.info(
                        "relay link up (%s, connection %d)", self.url, self.connects
                    )
                    self.connected.set()
                    await self._serve(ws)
                if ws.close_code == 4000:
                    # another daemon with the same token took over: don't fight it
                    logger.warning("another daemon took over the relay link")
                    backoff = self.backoff_max_s
            except InvalidStatus as err:
                code = err.response.status_code
                logger.error(
                    "relay refused the link (HTTP %d): check PAIRLINE_RELAY_TOKEN", code
                )
                backoff = self.backoff_max_s  # a bad token won't fix itself quickly
            except (OSError, ConnectionClosed, TimeoutError) as err:
                logger.warning("relay link down: %s", err or type(err).__name__)
            finally:
                self.connected.clear()
            if time.monotonic() - started > STABLE_AFTER_S:
                backoff = self.backoff_start_s
            delay = backoff * random.uniform(0.5, 1.5)  # jitter: no thundering herd
            logger.info("reconnecting to the relay in %.1f s", delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, self.backoff_max_s)

    async def _serve(self, ws) -> None:
        lock = asyncio.Lock()
        last_heard = time.monotonic()
        tasks: set[asyncio.Task] = set()

        async def send(message: dict) -> None:
            async with lock:
                await ws.send(json.dumps(message))

        async def heartbeat() -> None:
            while True:
                await send({"type": "ping"})
                await asyncio.sleep(self.heartbeat_s)
                if time.monotonic() - last_heard > self.dead_after_s:
                    logger.warning(
                        "no pong from the relay for %.0f s", self.dead_after_s
                    )
                    await ws.close(code=4001, reason="heartbeat missed")
                    return

        beat = asyncio.create_task(heartbeat())
        try:
            async for raw in ws:
                last_heard = time.monotonic()
                message = json.loads(raw)
                if message.get("type") == "request":
                    task = asyncio.create_task(self._answer(message, send))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
        finally:
            beat.cancel()
            for task in tasks:
                task.cancel()

    async def _answer(self, message: dict, send) -> None:
        method, path = message.get("method", ""), message.get("path", "")
        if not allowed(method, path):
            self.refused += 1
            logger.warning(
                "refused a relayed %s %s (not on the allowlist)", method, path
            )
            reply = {"status": 404, "body": {"detail": "Not found"}}
        else:
            self.forwarded += 1
            try:
                response = await self.local.request(
                    method, path, json=message.get("body") if method == "POST" else None
                )
                reply = {"status": response.status_code, "body": scrub(response.json())}
            except (httpx.HTTPError, ValueError) as err:
                logger.exception("relayed %s %s failed", method, path)
                reply = {
                    "status": 502,
                    "body": {"detail": f"daemon error: {type(err).__name__}"},
                }
        await send({"type": "response", "id": message.get("id"), **reply})
