"""The call agent passes the live feed and approvals to the phone, and diffs on request."""

import json
from types import SimpleNamespace

import httpx
import pytest

from pairline import live

pytestmark = pytest.mark.anyio
FAKE_KEY = "AKIA" + "Z" * 16


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeDaemon:
    def __init__(self):
        self.events = []
        self.waiting = []
        self.patch = ""

    async def activity(self, after=0):
        new = [e for e in self.events if e["seq"] > after]
        return {"events": new, "last": self.events[-1]["seq"] if self.events else 0}

    async def approvals(self):
        return self.waiting

    async def diff(self, session_id):
        if session_id == "down":
            raise httpx.ConnectError("no route")
        return {
            "is_repo": True,
            "stat": " db.py | 4 ++--",
            "untracked": [],
            "patch": self.patch,
        }


def entry(seq, title):
    return {
        "seq": seq,
        "kind": "run",
        "title": title,
        "session_id": "s1",
        "agent": "claude-code",
    }


async def test_sends_only_new_entries_in_order():
    daemon, sent = FakeDaemon(), []

    async def send(topic, text):
        sent.append((topic, json.loads(text)))

    bridge = live.LiveBridge(daemon, send)
    daemon.events = [entry(1, "Ran a"), entry(2, "Ran b")]
    await bridge.tick()
    await bridge.tick()  # nothing new: nothing sent
    daemon.events.append(entry(3, "Ran c"))
    await bridge.tick()
    feeds = [body["events"] for topic, body in sent if topic == live.ACTIVITY_TOPIC]
    assert [[e["seq"] for e in f] for f in feeds] == [[1, 2], [3]]


async def test_approvals_sent_when_they_change_and_masked():
    daemon, sent = FakeDaemon(), []

    async def send(topic, text):
        sent.append((topic, json.loads(text)))

    bridge = live.LiveBridge(daemon, send)
    await bridge.tick()  # first tick: the (empty) list
    daemon.waiting = [
        {"id": "approval-1", "agent": "claude-code", "session_id": "s1",
         "command": f"deploy --key {FAKE_KEY}", "why": "release", "deadline": 99.0}
    ]  # fmt: skip
    await bridge.tick()
    await bridge.tick()  # unchanged: not sent again
    lists = [body["approvals"] for topic, body in sent if topic == live.APPROVALS_TOPIC]
    assert len(lists) == 2 and lists[0] == []
    assert FAKE_KEY not in json.dumps(lists[1])
    assert lists[1][0]["id"] == "approval-1"


async def test_diff_is_masked_and_fits_an_rpc_reply():
    daemon = FakeDaemon()
    daemon.patch = f"+KEY={FAKE_KEY}\n" + "+x\n" * 10_000
    bridge = live.LiveBridge(daemon, None)
    reply = await bridge.diff("s1")
    assert len(reply.encode()) < 15 * 1024
    body = json.loads(reply)
    assert FAKE_KEY not in body["patch"] and body["patch"].endswith("on your laptop)")
    assert "error" in json.loads(await bridge.diff("down"))


async def test_attach_registers_the_diff_rpc_and_streams():
    daemon = FakeDaemon()
    daemon.events = [entry(1, "Ran pytest")]
    sent, handlers = [], {}

    class Participant:
        async def send_text(self, text, topic=""):
            sent.append(topic)

        def register_rpc_method(self, name):
            def deco(fn):
                handlers[name] = fn
                return fn

            return deco

    room = SimpleNamespace(local_participant=Participant())
    task = live.attach(room, daemon)
    import asyncio

    for _ in range(20):
        if live.ACTIVITY_TOPIC in sent:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    assert live.ACTIVITY_TOPIC in sent and live.APPROVALS_TOPIC in sent
    reply = await handlers[live.DIFF_METHOD](
        SimpleNamespace(payload='{"session_id": "s1"}')
    )
    assert json.loads(reply)["stat"] == " db.py | 4 ++--"
    assert "error" in json.loads(
        await handlers[live.DIFF_METHOD](SimpleNamespace(payload=""))
    )
