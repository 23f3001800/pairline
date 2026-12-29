"""Where the call agent reads agent sessions from.

DaemonSource   the daemon over HTTP: straight on the laptop, or through the
               relay when the call agent runs somewhere else
FixtureSource  recorded sessions, for tests
"""

import json
import os
from pathlib import Path
from typing import Protocol

import httpx

from pairline import DEFAULT_DAEMON_URL


class SessionSource(Protocol):
    async def sessions(self) -> list[dict]: ...
    async def diff(self, session_id: str) -> dict: ...


class DaemonSource:
    """The daemon's API, straight on the laptop or through the relay.

    Through the relay when PAIRLINE_RELAY_URL and PAIRLINE_RELAY_CLIENT_TOKEN
    are set (the call agent runs somewhere else); same requests either way.
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout_s: float = 5.0,
        token: str | None = None,
    ) -> None:
        relay = os.getenv("PAIRLINE_RELAY_URL")
        relay_token = os.getenv("PAIRLINE_RELAY_CLIENT_TOKEN")
        if base_url is None and relay and relay_token:
            base_url, token = relay, token or relay_token
        self.base_url = base_url or os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL)
        self.timeout_s = timeout_s
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.via_relay = token is not None

    async def _get(self, path: str):
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=self.timeout_s, headers=self.headers
        ) as c:
            response = await c.get(path)
            response.raise_for_status()
            return response.json()

    async def sessions(self) -> list[dict]:
        return await self._get("/sessions")

    async def diff(self, session_id: str) -> dict:
        return await self._get(f"/sessions/{session_id}/diff")

    async def activity(self, after: int = 0) -> dict:
        """The live feed: {"events": entries newer than `after`, "last": seq}."""
        return await self._get(f"/activity/after/{int(after)}")

    async def _post(self, path: str, body: dict) -> dict:
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=30, headers=self.headers
        ) as c:
            response = await c.post(path, json=body)
            if response.status_code in (404, 409):
                return {"error": response.json().get("detail", response.text)}
            response.raise_for_status()
            return response.json()

    async def steer(
        self, utterance: str, agent: str | None = None, frame: dict | None = None
    ) -> dict:
        """Start a steering flow; the reply has the read-back sentence.

        frame: optional {"jpeg_b64", "description", "source"} to attach.
        """
        body = {"utterance": utterance, "agent": agent, "frame": frame}
        return await self._post("/steering", body)

    async def confirm(self, thread_id: str, reply: str) -> dict:
        return await self._post(f"/steering/{thread_id}/confirm", {"reply": reply})

    async def approvals(self) -> list[dict]:
        """Risky commands waiting for your yes."""
        return await self._get("/approvals")

    async def decide_approval(self, approval_id: str, reply: str, hash_: str) -> dict:
        """Your words for one approval; the hash ties a yes to that exact command."""
        return await self._post(
            f"/approvals/{approval_id}/decide", {"reply": reply, "hash": hash_}
        )

    async def answer_call(self, call_id: str) -> dict:
        """You picked up a call from your agent: it resumes; returns the call."""
        return await self._post(f"/calls/{call_id}/answer", {})


class FixtureSource:
    """Recorded sessions: each fixture file holds one session and its diff."""

    def __init__(self, fixtures: list[dict]) -> None:
        self._fixtures = {f["session"]["id"]: f for f in fixtures}

    @classmethod
    def from_files(cls, paths: list[Path]) -> "FixtureSource":
        return cls([json.loads(p.read_text()) for p in paths])

    async def sessions(self) -> list[dict]:
        return [f["session"] for f in self._fixtures.values()]

    async def diff(self, session_id: str) -> dict:
        return self._fixtures[session_id]["diff"]
