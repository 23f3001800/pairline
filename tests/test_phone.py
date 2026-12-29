"""Phone calls: the agent dials you through a partner trunk; only you may call in."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from pairline.calls import Call, CallBook
from pairline.phone import PhoneRinger, Rings, caller_allowed, normalise
from pairline.ring import ringer_from_env

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup_phone

pytestmark = pytest.mark.anyio
ME = "+919876543210"


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeLiveKit:
    def __init__(self):
        self.dispatches, self.dialled, self.closed = [], [], 0
        outer = self

        class Dispatch:
            async def create_dispatch(self, req):
                outer.dispatches.append(req)

        class Sip:
            async def create_sip_participant(self, req):
                outer.dialled.append(req)

        self.agent_dispatch, self.sip = Dispatch(), Sip()

    async def aclose(self):
        self.closed += 1


def call() -> Call:
    return Call("abcdef123456", "k", "S", "claude-code", "Approve? git push", "high")


async def test_each_ring_dials_your_phone_into_a_room_with_the_call_agent():
    lk = FakeLiveKit()
    ringer = PhoneRinger("ST_out", "+91 98765 43210", make_api=lambda: lk)
    assert await ringer.ring(call(), "ring", 1) == 1
    assert await ringer.ring(call(), "ring", 2) == 1
    assert await ringer.ring(call(), "missed", 2) == 0  # a missed call isn't dialled
    first = lk.dialled[0]
    assert (first.sip_trunk_id, first.sip_call_to) == ("ST_out", ME)
    assert first.room_name == "pairline-phone-abcdef123456-1"
    assert dict(first.participant_attributes) == {"pairline.call_id": "abcdef123456"}
    assert first.ringing_timeout.seconds == 45 and not first.wait_until_answered
    assert [d.room for d in lk.dispatches] == [
        "pairline-phone-abcdef123456-1",
        "pairline-phone-abcdef123456-2",
    ]
    assert lk.dispatches[0].agent_name == "pairline"
    assert lk.closed == 2


async def test_a_failing_ringer_does_not_stop_the_others():
    class Broken:
        async def ring(self, *_):
            raise RuntimeError("down")

    class Works:
        async def ring(self, *_):
            return 1

    assert await Rings([Broken(), Works()]).ring(call(), "ring", 1) == 1


async def test_the_call_book_rings_app_and_phone(monkeypatch):
    monkeypatch.setenv("PAIRLINE_RING_URL", "https://example.invalid")
    monkeypatch.setenv("PAIRLINE_RING_TOKEN", "t")
    monkeypatch.setenv("PAIRLINE_SIP_OUTBOUND_TRUNK_ID", "ST_out")
    monkeypatch.setenv("PAIRLINE_PHONE_NUMBER", ME)
    monkeypatch.setenv("LIVEKIT_API_KEY", "k")
    ringer = ringer_from_env()
    assert isinstance(ringer, Rings)
    assert [type(r).__name__ for r in ringer.ringers] == ["PushRinger", "PhoneRinger"]
    monkeypatch.delenv("PAIRLINE_RING_URL")
    assert type(ringer_from_env()).__name__ == "PhoneRinger"
    book = CallBook(Rings([]))
    await book.close()


@pytest.mark.parametrize(
    ("attributes", "is_phone", "ok"),
    [
        ({}, False, True),  # the app: the call key already checked
        ({"sip.phoneNumber": ME}, True, True),
        ({"sip.phoneNumber": "+91 98765 43210"}, True, True),
        ({"sip.phoneNumber": "+14155550100"}, True, False),
        ({"sip.phoneNumber": "anonymous"}, True, False),
        ({}, True, False),
        ({"pairline.call_id": "abcdef123456"}, True, True),  # we dialled it
    ],
)
def test_only_your_numbers_get_through(attributes, is_phone, ok):
    assert caller_allowed(attributes, is_phone, {ME}) is ok


def test_numbers_must_be_international():
    assert normalise("+1 (415) 555-0100") == "+14155550100"
    for bad in ("09876543210", "+0123", "", "abc"):
        with pytest.raises(ValueError):
            normalise(bad)


def test_setup_makes_trunks_that_only_let_you_in():
    s = setup_phone.settings(
        {
            "PAIRLINE_SIP_ADDRESS": "sip:abcd.sip.vobiz.ai",
            "PAIRLINE_SIP_USERNAME": "u",
            "PAIRLINE_SIP_PASSWORD": "p",
            "PAIRLINE_NUMBER": "+91 80 1234 5678",
            "PAIRLINE_PHONE_NUMBER": ME,
            "PAIRLINE_SIP_COUNTRY": "in",
        }
    )
    out, inb = setup_phone.outbound(s), setup_phone.inbound(s)
    assert (out.address, list(out.numbers), out.destination_country) == (
        "abcd.sip.vobiz.ai",
        ["+918012345678"],
        "IN",
    )
    assert list(inb.numbers) == ["+918012345678"]
    assert list(inb.allowed_numbers) == [ME]
    rule = setup_phone.rule("ST_in")
    assert list(rule.trunk_ids) == ["ST_in"]
    assert rule.rule.dispatch_rule_individual.room_prefix == "pairline-phone-in-"
    assert [a.agent_name for a in rule.room_config.agents] == ["pairline"]
    with pytest.raises(SystemExit, match="PAIRLINE_NUMBER"):
        setup_phone.settings({"PAIRLINE_SIP_ADDRESS": "x", "PAIRLINE_PHONE_NUMBER": ME})


def test_the_call_agent_hangs_up_on_strangers(monkeypatch):
    """incoming_call raises CallerNotAllowed before anything is said."""
    import asyncio

    from livekit import rtc

    from pairline import voice_agent

    monkeypatch.setenv("PAIRLINE_PHONE_NUMBER", ME)
    stranger = SimpleNamespace(
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
        attributes={"sip.phoneNumber": "+14155550100"},
    )

    class Ctx:
        async def wait_for_participant(self):
            return stranger

    with pytest.raises(voice_agent.CallerNotAllowed):
        asyncio.run(voice_agent.incoming_call(Ctx(), None))
