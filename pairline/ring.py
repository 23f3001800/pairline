"""PushRinger: the daemon asks the call server to ring your phone (Web Push).

    daemon ── POST {PAIRLINE_RING_URL}/api/ring, Bearer PAIRLINE_RING_TOKEN ──►
    call server ── Web Push (VAPID) ──► push service ──► your phone

The call server holds the phone's push subscription and the VAPID key; the
daemon only sends what to show. Each ring carries an idempotency key
("<call id>:<kind>:<n>"), so a retried request never rings twice.
"""

from __future__ import annotations

import logging
import os

import httpx

from pairline.calls import Call, LogRinger, Ringer, RingKind

logger = logging.getLogger("pairline.ring")


class PushRinger:
    def __init__(
        self,
        base_url: str,
        token: str,
        timeout_s: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.transport = transport  # tests: the call server app in-process
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout_s = timeout_s

    async def ring(self, call: Call, kind: RingKind, n: int) -> int:
        body = {
            "key": f"{call.id}:{kind}:{n}",
            "call_id": call.id,
            "kind": kind,
            "ring": n,
            "agent": call.agent,
            "reason": call.reason,
            "urgency": call.urgency,
        }
        async with httpx.AsyncClient(
            timeout=self.timeout_s, transport=self.transport
        ) as client:
            for attempt in (1, 2):  # one retry; the key makes it safe
                try:
                    response = await client.post(
                        f"{self.base_url}/api/ring",
                        json=body,
                        headers={"Authorization": f"Bearer {self.token}"},
                    )
                    response.raise_for_status()
                    return int(response.json().get("sent", 0))
                except httpx.TransportError:
                    if attempt == 2:
                        raise
                    logger.warning("ring %s: retrying once", body["key"])
        return 0


class Rings:
    """Several ringers at once (app and phone): each failure stays its own."""

    def __init__(self, ringers: list[Ringer]) -> None:
        self.ringers = ringers

    async def ring(self, call: Call, kind: RingKind, n: int) -> int:
        sent = 0
        for ringer in self.ringers:
            try:
                sent += await ringer.ring(call, kind, n)
            except Exception:
                logger.exception("%s failed", type(ringer).__name__)
        return sent


def ringer_from_env() -> Ringer:
    """The app (Web Push) and/or your phone (pairline/phone.py), as set up."""
    ringers: list[Ringer] = []
    url, token = os.getenv("PAIRLINE_RING_URL"), os.getenv("PAIRLINE_RING_TOKEN")
    if url and token:
        ringers.append(PushRinger(url, token))
    if os.getenv("PAIRLINE_SIP_OUTBOUND_TRUNK_ID"):
        # Only then: the phone ringer needs LiveKit's SDK (the "call" extra).
        from pairline.phone import phone_ringer_from_env

        if (phone := phone_ringer_from_env()) is not None:
            ringers.append(phone)
    if not ringers:
        return LogRinger()
    return ringers[0] if len(ringers) == 1 else Rings(ringers)
