"""Phone calls through a partner's SIP trunk (Vobiz, Plivo, Twilio, ...) and LiveKit.

Pairline doesn't sell numbers: you get one from a partner (they do any KYC),
connect it to your LiveKit project with scripts/setup_phone.py, and then:

Out (your agent calls you): PhoneRinger dials your own phone for each ring.
    call_human ─► CallBook ─► PhoneRinger
        1. dispatch the Pairline call agent to a new room
        2. CreateSIPParticipant: LiveKit dials PAIRLINE_PHONE_NUMBER through
           your outbound trunk; the phone leg carries "pairline.call_id",
           so the call agent answers the call and reads its reason (the
           same path as tapping a notification in the app)

In (you call your agent): your partner number ─► inbound trunk (only your own
    number is allowed) ─► dispatch rule: one room per caller, with the call
    agent in it. The call agent checks the caller's number again
    (caller_allowed) before it says anything.

Environment:
  PAIRLINE_SIP_OUTBOUND_TRUNK_ID   from setup_phone.py
  PAIRLINE_PHONE_NUMBER            your own phone, E.164 (+919876543210)
  LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET   a LiveKit Cloud project
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable

from livekit import api

from pairline.calls import Call, Ringer, RingKind

logger = logging.getLogger("pairline.phone")
E164 = re.compile(r"^\+[1-9]\d{6,14}$")
AGENT_NAME = os.getenv("PAIRLINE_AGENT_NAME", "pairline")
RING_FOR_S = 45  # then the CallBook rings again or marks it missed


def normalise(number: str) -> str:
    number = re.sub(r"[\s().-]", "", number or "")
    if not E164.fullmatch(number):
        raise ValueError(f"not an international (E.164) number: {number!r}")
    return number


def allowed_numbers() -> set[str]:
    """Numbers that may call in: your own (comma-separated for several)."""
    raw = os.getenv("PAIRLINE_ALLOWED_CALLERS") or os.getenv(
        "PAIRLINE_PHONE_NUMBER", ""
    )
    return {normalise(n) for n in raw.split(",") if n.strip()}


def caller_allowed(
    attributes: dict[str, str], is_phone: bool, allowed: set[str]
) -> bool:
    """A phone caller must be one of your numbers; app callers have the call key."""
    if not is_phone:
        return True
    if attributes.get("pairline.call_id"):
        return True  # we dialled this leg ourselves (PhoneRinger)
    try:
        return normalise(attributes.get("sip.phoneNumber", "")) in allowed
    except ValueError:
        return False


class PhoneRinger:
    """Rings your phone once per ring; a missed call isn't dialled."""

    def __init__(
        self,
        trunk_id: str,
        to_number: str,
        make_api: Callable[[], api.LiveKitAPI] = api.LiveKitAPI,
        agent_name: str = AGENT_NAME,
    ) -> None:
        self.trunk_id = trunk_id
        self.to_number = normalise(to_number)
        self.make_api = make_api
        self.agent_name = agent_name

    async def ring(self, call: Call, kind: RingKind, n: int) -> int:
        if kind != "ring":
            return 0
        room = f"pairline-phone-{call.id}-{n}"
        lk = self.make_api()
        try:
            await lk.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(
                    agent_name=self.agent_name,
                    room=room,
                    metadata=json.dumps({"call_id": call.id}),
                )
            )
            await lk.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    sip_trunk_id=self.trunk_id,
                    sip_call_to=self.to_number,
                    room_name=room,
                    participant_identity=f"phone-{call.id}-{n}",
                    participant_name="You",
                    participant_attributes={"pairline.call_id": call.id},
                    ringing_timeout={"seconds": RING_FOR_S},
                    wait_until_answered=False,
                )
            )
        finally:
            await lk.aclose()
        logger.info("dialling your phone for call %s (ring %d)", call.id, n)
        return 1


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


def phone_ringer_from_env() -> PhoneRinger | None:
    trunk, number = (
        os.getenv("PAIRLINE_SIP_OUTBOUND_TRUNK_ID"),
        os.getenv("PAIRLINE_PHONE_NUMBER"),
    )
    if trunk and number and os.getenv("LIVEKIT_API_KEY"):
        return PhoneRinger(trunk, number)
    return None
