"""Connect a real phone number to the Chime support agent (LiveKit SIP).

Prerequisites (done by you, outside this repo):
  1. A LiveKit project with SIP: LiveKit Cloud (built in), or a self-hosted
     livekit-sip service + Redis. The local `livekit-server --dev` has no SIP.
  2. A phone number from a SIP provider (Twilio, Telnyx, Plivo, ...), with its
     SIP trunk pointed at your LiveKit project's SIP URI.
  3. LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET in .env set to that
     project, plus SIP_TRUNK_USERNAME / SIP_TRUNK_PASSWORD: the credentials
     your provider sends, so strangers can't place calls into your trunk.

What it creates in LiveKit:
  - an inbound trunk that accepts calls to your number, with a max call length
    and ring timeout so a stuck call can't run up the bill;
  - a dispatch rule that puts each call in its own new room `call-...`. The
    voice worker joins every new room, so the caller reaches the same agent as
    the browser.

Dry run (prints what it would create, changes nothing):
  uv run --env-file .env python -m scripts.setup_phone +61200000000
Create it:
  uv run --env-file .env python -m scripts.setup_phone +61200000000 --apply
"""

import argparse
import asyncio
import os
import re
import sys

from google.protobuf.duration_pb2 import Duration
from google.protobuf.json_format import MessageToDict
from livekit import api

TRUNK_NAME = "chime-support-inbound"
RULE_NAME = "chime-support-calls"
ROOM_PREFIX = "call-"  # same prefix the browser calls use (api/livekit_token.py)
MAX_CALL_MINUTES = 10
RING_TIMEOUT_SECONDS = 30
E164 = re.compile(r"^\+[1-9]\d{6,14}$")


def build_requests(
    number: str,
    *,
    username: str,
    password: str,
    allowed_addresses: list[str] | None = None,
) -> tuple[api.CreateSIPInboundTrunkRequest, api.CreateSIPDispatchRuleRequest]:
    """The trunk and rule to create. The rule's trunk id is filled in later."""
    if not E164.match(number):
        raise ValueError(f"{number!r} is not an E.164 number like +61200000000")
    if not (username and password) and not allowed_addresses:
        raise ValueError(
            "Set SIP_TRUNK_USERNAME and SIP_TRUNK_PASSWORD (or --allow an IP range): "
            "an open trunk lets anyone place calls into it at your cost."
        )
    trunk = api.CreateSIPInboundTrunkRequest(
        trunk=api.SIPInboundTrunkInfo(
            name=TRUNK_NAME,
            numbers=[number],
            auth_username=username,
            auth_password=password,
            allowed_addresses=allowed_addresses or [],
            max_call_duration=Duration(seconds=MAX_CALL_MINUTES * 60),
            ringing_timeout=Duration(seconds=RING_TIMEOUT_SECONDS),
        )
    )
    rule = api.CreateSIPDispatchRuleRequest(
        name=RULE_NAME,
        rule=api.SIPDispatchRule(
            dispatch_rule_individual=api.SIPDispatchRuleIndividual(
                room_prefix=ROOM_PREFIX
            )
        ),
    )
    return trunk, rule


def _redacted(message) -> dict:
    data = MessageToDict(message, preserving_proto_field_name=True)
    trunk = data.get("trunk", {})
    if trunk.get("auth_password"):
        trunk["auth_password"] = "***"
    return data


async def apply(trunk, rule) -> None:
    async with api.LiveKitAPI() as lk:  # reads LIVEKIT_URL / _API_KEY / _API_SECRET
        existing = await lk.sip.list_inbound_trunk(api.ListSIPInboundTrunkRequest())
        if any(t.name == TRUNK_NAME for t in existing.items):
            sys.exit(f"A trunk named {TRUNK_NAME!r} already exists; delete it first.")
        created = await lk.sip.create_inbound_trunk(trunk)
        rule.trunk_ids.append(created.sip_trunk_id)
        created_rule = await lk.sip.create_dispatch_rule(rule)
        print(
            f"Created trunk {created.sip_trunk_id} and rule {created_rule.sip_dispatch_rule_id}."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("number", help="your phone number in E.164, e.g. +61200000000")
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        help="provider IP/CIDR allowed to send calls",
    )
    parser.add_argument(
        "--apply", action="store_true", help="create it (default: dry run)"
    )
    args = parser.parse_args()

    try:
        trunk, rule = build_requests(
            args.number,
            username=os.getenv("SIP_TRUNK_USERNAME", ""),
            password=os.getenv("SIP_TRUNK_PASSWORD", ""),
            allowed_addresses=args.allow,
        )
    except ValueError as err:
        sys.exit(str(err))

    print("Inbound trunk:", _redacted(trunk))
    print("Dispatch rule:", _redacted(rule))
    if not args.apply:
        print("Dry run: nothing created. Add --apply to create it.")
        return
    if os.getenv("LIVEKIT_URL", "").startswith(("ws://localhost", "ws://127.0.0.1")):
        sys.exit(
            "LIVEKIT_URL is the local dev server, which has no SIP. Use LiveKit Cloud."
        )
    asyncio.run(apply(trunk, rule))


if __name__ == "__main__":
    main()
