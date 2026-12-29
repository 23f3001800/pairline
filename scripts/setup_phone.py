"""Connect a phone number from a partner (Vobiz, Plivo, Twilio, ...) to LiveKit.

Pairline doesn't sell numbers or do KYC: sign up with the partner on their
site, buy a number, and create a SIP trunk there. Put in .env:

  PAIRLINE_SIP_ADDRESS        the partner trunk's SIP domain, e.g. xxxx.sip.vobiz.ai
  PAIRLINE_SIP_USERNAME       the trunk's username   (outbound calls)
  PAIRLINE_SIP_PASSWORD       the trunk's password   (never printed)
  PAIRLINE_NUMBER             the number you bought, E.164 (+91...)
  PAIRLINE_PHONE_NUMBER       your own phone, E.164: the only number that may
                              call in, and the one your agent rings
  PAIRLINE_SIP_COUNTRY        optional, e.g. IN (keeps the call in-country)

and LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET for a LiveKit Cloud
project. Then:

  set -a; . ./.env; set +a
  uv run python scripts/setup_phone.py            # create or update
  uv run python scripts/setup_phone.py --delete   # remove what it made

It makes, in your LiveKit project:
  - an outbound trunk to the partner (your agent calls you)
  - an inbound trunk for your number that allows only PAIRLINE_PHONE_NUMBER
  - a dispatch rule: one room per caller, with the Pairline call agent
and writes the ids to .env. Last step, on the partner's side: point the
number's inbound trunk at your LiveKit project's SIP URI (LiveKit Cloud →
Settings → Project → SIP URI).
"""

import argparse
import asyncio
import os
import pathlib
import sys

from livekit import api

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from deploy_relay import write_env

from pairline.phone import AGENT_NAME, normalise

NAME = "pairline"


def settings(env: dict) -> dict:
    missing = [
        k
        for k in ("PAIRLINE_SIP_ADDRESS", "PAIRLINE_NUMBER", "PAIRLINE_PHONE_NUMBER")
        if not env.get(k)
    ]
    if missing:
        raise SystemExit(f"Set {', '.join(missing)} in .env (see this script's help).")
    return {
        "address": env["PAIRLINE_SIP_ADDRESS"].removeprefix("sip:").strip("/"),
        "username": env.get("PAIRLINE_SIP_USERNAME", ""),
        "password": env.get("PAIRLINE_SIP_PASSWORD", ""),
        "number": normalise(env["PAIRLINE_NUMBER"]),
        "mine": normalise(env["PAIRLINE_PHONE_NUMBER"]),
        "country": env.get("PAIRLINE_SIP_COUNTRY", "").upper(),
    }


def outbound(s: dict) -> api.SIPOutboundTrunkInfo:
    return api.SIPOutboundTrunkInfo(
        name=NAME,
        address=s["address"],
        numbers=[s["number"]],
        auth_username=s["username"],
        auth_password=s["password"],
        destination_country=s["country"],
    )


def inbound(s: dict) -> api.SIPInboundTrunkInfo:
    return api.SIPInboundTrunkInfo(
        name=NAME,
        numbers=[s["number"]],
        allowed_numbers=[s["mine"]],  # nobody else can reach your agent
        krisp_enabled=True,
    )


def rule(inbound_id: str) -> api.CreateSIPDispatchRuleRequest:
    return api.CreateSIPDispatchRuleRequest(
        name=NAME,
        trunk_ids=[inbound_id],
        rule=api.SIPDispatchRule(
            dispatch_rule_individual=api.SIPDispatchRuleIndividual(
                room_prefix="pairline-phone-in-"
            )
        ),
        room_config=api.RoomConfiguration(
            agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)]
        ),
    )


async def ours(lk: api.LiveKitAPI) -> dict:
    out = await lk.sip.list_outbound_trunk(api.ListSIPOutboundTrunkRequest())
    inb = await lk.sip.list_inbound_trunk(api.ListSIPInboundTrunkRequest())
    rules = await lk.sip.list_dispatch_rule(api.ListSIPDispatchRuleRequest())
    return {
        "out": [t.sip_trunk_id for t in out.items if t.name == NAME],
        "in": [t.sip_trunk_id for t in inb.items if t.name == NAME],
        "rules": [r.sip_dispatch_rule_id for r in rules.items if r.name == NAME],
    }


async def setup(env: dict) -> None:
    s = settings(env)
    lk = api.LiveKitAPI()
    try:
        await remove(lk, quiet=True)  # replace, so a changed number takes effect
        out = await lk.sip.create_outbound_trunk(
            api.CreateSIPOutboundTrunkRequest(trunk=outbound(s))
        )
        inb = await lk.sip.create_inbound_trunk(
            api.CreateSIPInboundTrunkRequest(trunk=inbound(s))
        )
        made = await lk.sip.create_dispatch_rule(rule(inb.sip_trunk_id))
    finally:
        await lk.aclose()
    write_env(
        {
            "PAIRLINE_SIP_OUTBOUND_TRUNK_ID": out.sip_trunk_id,
            "PAIRLINE_SIP_INBOUND_TRUNK_ID": inb.sip_trunk_id,
            "PAIRLINE_SIP_DISPATCH_RULE_ID": made.sip_dispatch_rule_id,
        }
    )
    print(f"Outbound trunk {out.sip_trunk_id}: your agent can call {s['mine']}.")
    print(
        f"Inbound trunk {inb.sip_trunk_id} for {s['number']}: only {s['mine']} may call."
    )
    print(f"Dispatch rule {made.sip_dispatch_rule_id}: each call gets the call agent.")
    print(
        "Last step: on the partner's site, point the number's inbound trunk at "
        "your LiveKit project's SIP URI (LiveKit Cloud → Settings → Project)."
    )


async def remove(lk: api.LiveKitAPI, quiet: bool = False) -> None:
    found = await ours(lk)
    for rule_id in found["rules"]:
        await lk.sip.delete_dispatch_rule(
            api.DeleteSIPDispatchRuleRequest(sip_dispatch_rule_id=rule_id)
        )
    for trunk_id in found["out"] + found["in"]:
        await lk.sip.delete_trunk(api.DeleteSIPTrunkRequest(sip_trunk_id=trunk_id))
    if not quiet:
        print(f"Removed {sum(len(v) for v in found.values())} Pairline SIP items.")


async def delete() -> None:
    lk = api.LiveKitAPI()
    try:
        await remove(lk)
    finally:
        await lk.aclose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete", action="store_true")
    args = parser.parse_args()
    asyncio.run(delete() if args.delete else setup(dict(os.environ)))


if __name__ == "__main__":
    main()
