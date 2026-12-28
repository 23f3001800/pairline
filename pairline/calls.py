"""Your agent calls you: one ringing call per request, in the daemon.

    call_human ─► CallBook.start ─► ring ─ 60 s ─► ring again ─ 60 s ─► missed
                                      │                │
                                      └── answered (you tapped the notification
                                          and the call agent picked up)

- The agent is paused from the first ring. Answering resumes it (you can
  steer it on the call); a missed call keeps it paused until you call back.
- One idempotency key per request: the same key, or the same reason from the
  same session while that call is still open, never rings twice.
- The reason leaves the laptop (to the push service and your phone), so
  secrets in it are masked locally first and it is cut to 200 characters.

Ringer: how a ring reaches you. LogRinger only logs (no phone set up);
pairline.ring.PushRinger asks the call server to send a Web Push.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pairline.guard import local_mask
from pairline.sessions import now

logger = logging.getLogger("pairline.calls")

RING_AGAIN_AFTER_S = 60.0
GIVE_UP_AFTER_S = 60.0
MAX_REASON = 200

State = Literal["ringing", "answered", "missed"]
RingKind = Literal["ring", "missed"]


@dataclass
class Call:
    id: str
    key: str
    session_id: str
    agent: str
    reason: str
    urgency: str
    state: State = "ringing"
    rings: int = 0
    delivered: int = 0  # phones the push service accepted, over all rings
    created_at: str = field(default_factory=now)
    ended_at: str | None = None
    settled: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def view(self) -> dict:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "agent": self.agent,
            "reason": self.reason,
            "urgency": self.urgency,
            "state": self.state,
            "rings": self.rings,
            "delivered": self.delivered,
            "created_at": self.created_at,
            "ended_at": self.ended_at,
        }


class Ringer(Protocol):
    async def ring(self, call: Call, kind: RingKind, n: int) -> int:
        """Ring (or tell of a missed call); returns how many phones got it."""
        ...


class LogRinger:
    """No phone set up: the ring only shows in the daemon's log."""

    async def ring(self, call: Call, kind: RingKind, n: int) -> int:
        logger.warning(
            "CALL %s %s #%d from %s: %s", call.id, kind, n, call.agent, call.reason
        )
        return 0


def clean_reason(reason: str) -> str:
    text = " ".join(local_mask(reason)[0].split())
    return text if len(text) <= MAX_REASON else text[: MAX_REASON - 1] + "…"


class CallBook:
    def __init__(
        self,
        ringer: Ringer | None = None,
        ring_again_after_s: float = RING_AGAIN_AFTER_S,
        give_up_after_s: float = GIVE_UP_AFTER_S,
        on_change: Callable[[Call], None] | None = None,
    ) -> None:
        self.ringer = ringer or LogRinger()
        self.ring_again_after_s = ring_again_after_s
        self.give_up_after_s = give_up_after_s
        self.on_change = on_change
        self.calls: dict[str, Call] = {}
        self.by_key: dict[str, Call] = {}
        self.tasks: set[asyncio.Task] = set()

    def start(
        self, session_id: str, agent: str, reason: str, urgency: str, key: str
    ) -> tuple[Call, bool]:
        """Returns (call, is_new). A repeat of an open call returns that call."""
        if key in self.by_key:
            return self.by_key[key], False
        reason = clean_reason(reason)
        for call in self.calls.values():
            if (
                call.session_id == session_id
                and call.state != "answered"
                and call.reason.casefold() == reason.casefold()
            ):
                self.by_key[key] = call
                return call, False
        call = Call(uuid.uuid4().hex[:12], key, session_id, agent, reason, urgency)
        self.calls[call.id] = call
        self.by_key[key] = call
        task = asyncio.create_task(self._ring_until_settled(call))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        self._changed(call)
        return call, True

    async def _ring(self, call: Call, kind: RingKind, n: int) -> None:
        try:
            call.delivered += await self.ringer.ring(call, kind, n)
        except Exception:  # a failed ring must not stop the schedule
            logger.exception("ringing call %s failed", call.id)

    async def _wait_for_answer(self, call: Call, seconds: float) -> bool:
        try:
            await asyncio.wait_for(call.settled.wait(), seconds)
        except TimeoutError:
            return False
        return True

    async def _ring_until_settled(self, call: Call) -> None:
        for n, wait_s in ((1, self.ring_again_after_s), (2, self.give_up_after_s)):
            call.rings = n
            await self._ring(call, "ring", n)
            if await self._wait_for_answer(call, wait_s):
                return
        call.state = "missed"
        call.ended_at = now()
        call.settled.set()
        self._changed(call)
        await self._ring(call, "missed", call.rings)

    def get(self, call_id: str) -> Call:
        return self.calls[call_id]

    def answer(self, call_id: str) -> Call:
        """You picked up (also a missed call, when you call back from it)."""
        call = self.calls[call_id]
        if call.state != "answered":
            call.state = "answered"
            call.ended_at = now()
            call.settled.set()
            self._changed(call)
        return call

    async def wait(self, call: Call) -> Call:
        await call.settled.wait()
        return call

    def _changed(self, call: Call) -> None:
        if self.on_change:
            self.on_change(call)

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        for task in list(self.tasks):
            try:
                await task
            except asyncio.CancelledError:
                pass
