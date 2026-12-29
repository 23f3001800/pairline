"""On a call: pass the live activity feed to your phone, and diffs on request.

The call agent is already in the call's LiveKit room, and it can reach the
daemon (directly, or through the relay). So it is the bridge:

  daemon feed ──poll──► LiveBridge ──text stream "pairline.activity"──► app
  daemon approvals ─────►           ──text stream "pairline.approvals"─► app
  app ──RPC "pairline.diff" {session_id}──► LiveBridge ──► daemon diff (masked)

Everything sent is already masked on the laptop (pairline/activity.py); the
diff is masked again here, since it is the agent's files.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

import httpx

from pairline.guard import local_mask

logger = logging.getLogger("pairline.live")

ACTIVITY_TOPIC = "pairline.activity"
APPROVALS_TOPIC = "pairline.approvals"
DIFF_METHOD = "pairline.diff"
POLL_S = 1.5
# LiveKit RPC replies are limited to 15 KiB: keep a diff well under it.
DIFF_CHARS = 12_000
REPLY_BYTES = 14_000

Send = Callable[[str, str], Awaitable[None]]  # (topic, text)


class LiveBridge:
    def __init__(self, source, send: Send, poll_s: float = POLL_S) -> None:
        self.source = source
        self.send = send
        self.poll_s = poll_s
        self.last = 0
        self.approvals_seen: str | None = None

    async def tick(self) -> None:
        """One poll: new feed entries, and the approvals list if it changed."""
        feed = await self.source.activity(self.last)
        events = feed.get("events", [])
        if events:
            self.last = events[-1]["seq"]
            await self.send(ACTIVITY_TOPIC, json.dumps({"events": events}))
        else:
            self.last = max(self.last, feed.get("last", 0))
        waiting = [
            {
                "id": a.get("id"),
                "agent": a.get("agent"),
                "session_id": a.get("session_id"),
                "command": local_mask(a.get("command", ""))[0],
                "why": local_mask(a.get("why") or a.get("reason") or "")[0],
                "deadline": a.get("deadline"),
            }
            for a in await self.source.approvals()
        ]
        text = json.dumps({"approvals": waiting})
        if text != self.approvals_seen:
            self.approvals_seen = text
            await self.send(APPROVALS_TOPIC, text)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except (httpx.HTTPError, ValueError, KeyError):
                logger.warning("live feed: couldn't reach the daemon", exc_info=True)
            await asyncio.sleep(self.poll_s)

    async def diff(self, session_id: str) -> str:
        """The session's uncommitted changes, masked and cut to fit an RPC reply."""
        try:
            report = await self.source.diff(session_id)
        except httpx.HTTPError:
            return json.dumps({"error": "Couldn't get the diff from your laptop."})
        patch = local_mask(report.get("patch", ""))[0]
        body = {
            "session_id": session_id,
            "is_repo": report.get("is_repo", False),
            "stat": local_mask(report.get("stat", ""))[0],
            "untracked": report.get("untracked", [])[:50],
            "patch": patch,
        }
        # JSON escaping makes text longer: measure the reply itself.
        limit = DIFF_CHARS
        while len(json.dumps(body).encode()) > REPLY_BYTES and limit > 500:
            body["patch"] = (
                patch[:limit] + "\n… (cut short: see the rest on your laptop)"
            )
            limit = int(limit * 0.8)
        return json.dumps(body)


def attach(room, source) -> asyncio.Task:
    """Start the bridge in a call's room; returns its task (cancel on hang-up)."""

    async def send(topic: str, text: str) -> None:
        await room.local_participant.send_text(text, topic=topic)

    bridge = LiveBridge(source, send)

    @room.local_participant.register_rpc_method(DIFF_METHOD)
    async def _diff(data) -> str:
        try:
            session_id = json.loads(data.payload or "{}").get("session_id", "")
        except ValueError:
            session_id = ""
        if not session_id:
            return json.dumps({"error": "Which session?"})
        return await bridge.diff(session_id)

    return asyncio.create_task(bridge.run())
