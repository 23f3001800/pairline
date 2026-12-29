"""End-to-end check of "your agent calls you", in a real browser.

    cd pairline-app && pnpm build && cd ..
    set -a; . ./.env; set +a
    PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright uv run python scripts/demo_ring.py

Runs on 127.0.0.1: livekit-server --dev, the daemon (rings 8 s apart here,
60 s normally), the voice worker, the call server and the built app. A
stand-in coding agent calls call_human twice:

1. Nobody answers: ring, ring again, missed; the agent stays paused. Then you
   call back from the missed-call notification: the agent resumes.
2. You answer while it rings: call_human returns "answered". A retry with the
   same idempotency key returns the same call and doesn't ring again.

Real: daemon, call server (ring token, idempotency, message), the app's
service worker (notifications), the app, the voice agent (greets with the
reason). Stand-in: the push service. Browsers under automation can't get a
push subscription, so the call server's message is handed to the service
worker through Chrome's DevTools protocol (ServiceWorker.deliverPushMessage);
encryption to a real phone is covered by pywebpush and tested on a phone.
Tapping a notification is done by opening its URL, which is all the
service worker's click handler does. Notes: docs/ring-demo.md.
"""

import asyncio
import json
import os
import pathlib
import secrets
import sys
import time
import wave

import httpx
import uvicorn
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from demo_app import start_livekit
from demo_relay import LOGS, start, stop, wait_http

from pairline.call_server import create_app
from pairline.push import MemoryPushStore, Sender, make_keys
from pairline.relay_protocol import token_hash

APP = "http://localhost:3000"
DAEMON = "http://127.0.0.1:7851"
SESSION = "demo-agent"
MISSED_REASON = "Should I delete the old staging database? It has 2 GB of test data."
ANSWER_REASON = "Tests pass. Approve pushing the release branch to main?"
RING_GAP_S = 8
LK = {
    "LIVEKIT_URL": "ws://127.0.0.1:7880",
    "LIVEKIT_API_KEY": "devkey",
    "LIVEKIT_API_SECRET": "secret",
}
NOTIFICATIONS = """navigator.serviceWorker.ready
  .then(r => r.getNotifications())
  .then(ns => ns.map(n => ({title: n.title, body: n.body, url: n.data && n.data.url})))"""


def silence_wav(path: pathlib.Path) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * 120)


class PushService:
    """Stands in for FCM/APNs: hands the call server's message to the browser."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.cdp = None
        self.registration_id = None
        self.messages: list[dict] = []

    def send(self, subscription_info, data, **_kwargs) -> None:  # webpush()'s shape
        self.messages.append(json.loads(data))
        future = asyncio.run_coroutine_threadsafe(
            self.cdp.send(
                "ServiceWorker.deliverPushMessage",
                {"origin": APP, "registrationId": self.registration_id, "data": data},
            ),
            self.loop,
        )
        future.result(timeout=10)


async def wait_for(check, timeout_s: float, what: str):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if value := await check():
            return value
        await asyncio.sleep(0.25)
    raise TimeoutError(what)


async def main() -> int:
    LOGS.mkdir(exist_ok=True)
    for name in ("livekit", "daemon", "worker", "app"):
        (LOGS / f"{name}.log").unlink(missing_ok=True)
    call_key, ring_token = secrets.token_urlsafe(18), secrets.token_urlsafe(24)
    wav = LOGS / "silence.wav"
    silence_wav(wav)
    base = {k: v for k, v in os.environ.items() if not k.startswith("PAIRLINE_RELAY")}
    os.environ.update({f"PAIRLINE_{k}": v for k, v in LK.items()})

    push = PushService()
    store = MemoryPushStore()
    store.add(  # the phone's subscription (see the docstring)
        {
            "endpoint": "https://fcm.googleapis.com/fcm/send/demo",
            "keys": {"p256dh": "B" + "A" * 86, "auth": "A" * 22},
        }
    )
    private, public = make_keys()
    calls_app = create_app(
        token_hash(call_key),
        [APP],
        ring_token_sha256=token_hash(ring_token),
        push_store=store,
        sender=Sender(store, private, "https://example.com", send=push.send),
        vapid_public_key=public,
    )
    calls_server = uvicorn.Server(
        uvicorn.Config(calls_app, host="127.0.0.1", port=7803, log_level="warning")
    )
    procs, notes = [], []
    calls_task = asyncio.create_task(calls_server.serve())
    try:
        procs.append(start_livekit())
        procs.append(
            start(
                "daemon",
                ["-m", "uvicorn", "pairline.daemon:app", "--port", "7851"],
                {
                    **base,
                    "PAIRLINE_DB": str(LOGS / "ring-steering.sqlite"),
                    "PAIRLINE_RING_URL": "http://127.0.0.1:7803",
                    "PAIRLINE_RING_TOKEN": ring_token,
                    "PAIRLINE_RING_AGAIN_S": str(RING_GAP_S),
                    "PAIRLINE_RING_GIVE_UP_S": str(RING_GAP_S),
                },
            )
        )
        procs.append(
            start(
                "worker",
                ["-m", "pairline.voice_agent", "start"],
                {**base, **LK, "PAIRLINE_DAEMON_URL": DAEMON},
            )
        )
        procs.append(
            start(
                "app",
                [
                    "-m",
                    "http.server",
                    "3000",
                    "--bind",
                    "127.0.0.1",
                    "-d",
                    "pairline-app/out",
                ],
                base,
            )
        )
        for url in (f"{DAEMON}/health", "http://127.0.0.1:7803/api/health", APP):
            await wait_http(url)
        await wait_for(
            lambda: asyncio.sleep(
                0, "registered worker" in (LOGS / "worker.log").read_text()
            ),
            90,
            "voice worker",
        )
        daemon = httpx.AsyncClient(base_url=DAEMON, timeout=60)
        agent = {"agent": "claude-code"}
        await daemon.post(
            f"/sessions/{SESSION}/register", json=agent | {"cwd": "/home/dev/shop"}
        )

        async def call_human(reason: str, key: str) -> dict:
            body = agent | {"reason": reason, "urgency": "high", "idempotency_key": key}
            reply = await daemon.post(f"/sessions/{SESSION}/call_human", json=body)
            return reply.json()

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                channel="chromium",  # full Chromium: the headless shell has no notifications
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    f"--use-file-for-fake-audio-capture={wav}%noloop",
                    "--autoplay-policy=no-user-gesture-required",
                ],
            )
            context = await browser.new_context(
                viewport={"width": 390, "height": 844}, device_scale_factor=2
            )
            await context.grant_permissions(["notifications"], origin=APP)
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            push.cdp = await context.new_cdp_session(page)
            registrations = []
            push.cdp.on(
                "ServiceWorker.workerRegistrationUpdated",
                lambda e: registrations.extend(e["registrations"]),
            )
            await push.cdp.send("ServiceWorker.enable")
            await page.goto(APP + "/call")
            await page.get_by_label("Your call key").fill(call_key)
            await page.get_by_role("button", name="Save on this device").click()
            await page.evaluate("navigator.serviceWorker.ready")
            push.registration_id = await wait_for(
                lambda: asyncio.sleep(
                    0,
                    next(
                        (
                            r["registrationId"]
                            for r in registrations
                            if not r["isDeleted"]
                        ),
                        None,
                    ),
                ),
                10,
                "service worker registration",
            )

            async def notifications() -> list[dict]:
                return await page.evaluate(NOTIFICATIONS)

            async def transcript_has(text: str) -> bool:
                return text.lower() in (await page.inner_text("body")).lower()

            # 1. Nobody answers: ring, ring again, missed, agent paused.
            t0 = time.monotonic()
            missed_task = asyncio.create_task(call_human(MISSED_REASON, "demo-key-1"))
            first = await wait_for(notifications, 10, "first ring")
            notes.append(f"{time.monotonic() - t0:4.1f} s  ring 1: {first[0]['title']}")
            await wait_for(
                lambda: asyncio.sleep(0, len(push.messages) >= 2), 20, "ring 2"
            )
            notes.append(
                f"{time.monotonic() - t0:4.1f} s  ring 2 (same notification rings again)"
            )
            missed = await asyncio.wait_for(missed_task, 40)
            shown = await wait_for(  # the missed-call note replaces the ring
                lambda: _titled(notifications, "Missed call"), 10, "missed note"
            )
            notes.append(
                f"{time.monotonic() - t0:4.1f} s  call_human returned: "
                f"{missed['call']['state']}, agent paused = {missed['paused']['state']}; "
                f"notification now: {shown[0]['title']}"
            )
            status = await daemon.post(
                f"/sessions/{SESSION}/status",
                json=agent | {"summary": "x", "step": "y"},
            )
            still_paused = status.json()["paused"]["state"] == "missed"

            # Call back from the missed-call notification.
            await page.goto(APP + shown[0]["url"])
            await page.get_by_role("button", name="Answer").wait_for()
            await asyncio.sleep(0.8)  # the views fade in over 0.5 s
            await page.screenshot(path=str(ROOT / "docs" / "ring-1-missed-call.png"))
            await page.get_by_role("button", name="Answer").click()
            await page.get_by_label("Toggle transcript").click(timeout=20_000)
            await wait_for(
                lambda: transcript_has("It has 2 GB of test data."),
                40,
                "greeting",
            )
            await asyncio.sleep(0.8)  # the views fade in over 0.5 s
            await page.screenshot(path=str(ROOT / "docs" / "ring-2-called-back.png"))
            session = (await daemon.get("/sessions")).json()[0]
            resumed = session["paused"] is None
            notes.append(
                "called back: the call agent opened with the reason; agent resumed = "
                f"{resumed}"
            )
            await page.get_by_role("button", name="End call").click()

            # 2. You answer while it rings; a retry never rings twice.
            sent_before = len(push.messages)
            t1 = time.monotonic()
            answer_task = asyncio.create_task(call_human(ANSWER_REASON, "demo-key-2"))
            ring = await wait_for(
                lambda: asyncio.sleep(
                    0,
                    [n for n in [*push.messages[sent_before:]] if n["kind"] == "ring"],
                ),
                10,
                "ring",
            )
            retry = await call_human_nowait(daemon, agent, ANSWER_REASON, "demo-key-2")
            await page.goto(
                APP
                + "/call?"
                + str(
                    httpx.QueryParams(
                        {
                            "call": ring[0]["call_id"],
                            "agent": "claude-code",
                            "reason": ANSWER_REASON,
                        }
                    )
                )
            )
            await page.get_by_role("button", name="Answer").click()
            answered = await asyncio.wait_for(answer_task, 40)
            notes.append(
                f"{time.monotonic() - t1:4.1f} s  answered while ringing: call_human "
                f"returned {answered['call']['state']} after {answered['call']['rings']} "
                f"ring(s); retry with the same key: same call = "
                f"{retry['call']['id'] == answered['call']['id']}, repeat = {retry['repeat']}"
            )
            rings_for_call_2 = [
                m
                for m in push.messages[sent_before:]
                if m["call_id"] == ring[0]["call_id"]
            ]
            await page.get_by_label("Toggle transcript").click(timeout=20_000)
            await wait_for(
                lambda: transcript_has("release branch to main?"), 40, "greeting 2"
            )
            await asyncio.sleep(0.8)  # the views fade in over 0.5 s
            await page.screenshot(path=str(ROOT / "docs" / "ring-3-answered.png"))
            transcript = await page.inner_text("body")
            await browser.close()
        await daemon.aclose()
    finally:
        calls_server.should_exit = True
        await calls_task
        for proc in reversed(procs):
            stop(proc)

    ok = (
        missed["call"]["state"] == "missed"
        and missed["call"]["rings"] == 2
        and still_paused
        and resumed
        and answered["call"]["state"] == "answered"
        and retry["repeat"]
        and len(rings_for_call_2) == 1
    )
    kinds = [f"{m['kind']} {m['ring']}" for m in push.messages]
    lines = [
        "# Ring demo: your agent calls you (local)",
        "",
        "Produced by `scripts/demo_ring.py`. Real daemon, call server, service",
        "worker, app and voice agent; the push service is a stand-in (see the",
        "script's docstring). Rings were 8 s apart here (60 s normally).",
        "",
        f"- Result: {'PASS' if ok else 'FAIL'}",
        *[f"- {n}" for n in notes],
        f"- Paused after the missed call (status reply): {still_paused}",
        f"- Push messages sent, in order: {', '.join(kinds)}",
        f"- Page errors: {errors or 'none'}",
        "",
        "## What the app showed after answering call 2",
        "",
        "```",
        *[line for line in transcript.splitlines() if line.strip()][:12],
        "```",
        "",
        (
            "![missed call](ring-1-missed-call.png) "
            "![called back](ring-2-called-back.png) "
            "![answered](ring-3-answered.png)"
        ),
        "",
    ]
    (ROOT / "docs" / "ring-demo.md").write_text("\n".join(lines))
    print("\n".join(lines))
    return 0 if ok else 1


async def _titled(notifications, prefix: str) -> list[dict]:
    shown = await notifications()
    return shown if shown and shown[0]["title"].startswith(prefix) else []


async def call_human_nowait(daemon, agent, reason, key) -> dict:
    body = agent | {
        "reason": reason,
        "urgency": "high",
        "idempotency_key": key,
        "wait": False,
    }
    return (await daemon.post(f"/sessions/{SESSION}/call_human", json=body)).json()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
