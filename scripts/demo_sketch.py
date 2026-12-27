"""End-to-end: a camera photo of a sketch becomes an instruction an agent acts on.

1. Draws a photo-like pen sketch of a notes page (docs/sketch-photo.jpg).
2. Local LiveKit: "developer" publishes a camera track playing desk -> sketch
   being moved into place -> sketch held still. The call side subscribes and
   runs the real FrameWatcher (samples every 2.5 s, 1 s while a change
   settles; only changed + stable frames go to the vision model).
3. Starts Claude Code on a plain notes page in a throwaway repo.
4. The call agent (text in place of speech) hears "Make the page look like
   this" and "Yes"; the frame and its description go with the instruction.
5. Checks the agent's index.html against the sketch. Writes docs/sketch-demo.md.

    uv run --env-file .env python -m scripts.demo_sketch
"""

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import numpy as np
from livekit import api, rtc
from livekit.agents import AgentSession
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from pairline.frames import FrameWatcher, latest_video_frame_grabber
from pairline.sources import DaemonSource
from pairline.voice_agent import CallAgent, call_llm

ROOT = Path(__file__).resolve().parent.parent
LK_URL, LK_KEY, LK_SECRET = "ws://127.0.0.1:7880", "devkey", "secret"
DAEMON = "http://127.0.0.1:7831"
W, H = 640, 480
PHOTO = ROOT / "docs" / "sketch-photo.jpg"
REPORT = ROOT / "docs" / "sketch-demo.md"
SKETCH_WORDS = ("my notes", "search", "add")

TASK = (
    "Build a small notes web page in this folder, in three steps. Step 1: write "
    "index.html with a heading 'Notes' and a list of three example notes. Step 2: add "
    "style.css and link it. Step 3: add a short README.md. Before each step and after "
    "the last one, call the pairline get_guidance tool and follow any guidance it "
    "returns (it can change the design, and may include a picture to open). Call "
    "pairline report_status at the start of each step ('step-1', 'step-2', 'step-3'). "
    "When the steps are done, wait for review: call get_guidance, and if there is none, "
    "run `sleep 5` and check again, up to 6 times. Then report_status 'done'. Don't commit."
)


def sketch_photo() -> Image.Image:
    """A blue-pen wireframe on slightly uneven paper, as a phone camera sees it."""
    paper = np.full((H, W, 3), (236, 232, 222), dtype=np.float32)
    paper *= np.linspace(1.0, 0.9, W)[None, :, None]  # light falls off to one side
    img = Image.fromarray(paper.astype(np.uint8))
    d = ImageDraw.Draw(img)
    pen, big, small = (
        (40, 60, 150),
        ImageFont.load_default(34),
        ImageFont.load_default(22),
    )
    d.rectangle((60, 40, 580, 110), outline=pen, width=4)
    d.text((80, 55), "My Notes", fill=pen, font=big)
    d.rectangle((60, 130, 580, 175), outline=pen, width=3)
    d.text((75, 140), "Search...", fill=pen, font=small)
    for i, y in enumerate((195, 260, 325)):
        d.rectangle((60, y, 580, y + 50), outline=pen, width=3)
        d.line((80, y + 18, 380 - 60 * i, y + 18), fill=pen, width=3)
        d.line((80, y + 34, 300 - 40 * i, y + 34), fill=pen, width=2)
    d.ellipse((490, 390, 570, 470), outline=pen, width=4)
    d.text((510, 412), "Add", fill=pen, font=small)
    img = img.rotate(-2.5, resample=Image.Resampling.BICUBIC, fillcolor=(120, 100, 80))
    noisy = np.asarray(img, dtype=np.float32) + np.random.default_rng(7).normal(
        0, 4, (H, W, 3)
    )
    return Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(0.6)
    )


def desk() -> Image.Image:
    rng = np.random.default_rng(3)
    wood = np.tile(np.linspace(110, 150, W)[None, :, None], (H, 1, 3)) * np.array(
        [1.0, 0.8, 0.6]
    )
    return Image.fromarray(
        np.clip(wood + rng.normal(0, 5, (H, W, 3)), 0, 255).astype(np.uint8)
    )


def frame_at(t: float, photo: Image.Image, background: Image.Image) -> Image.Image:
    """The camera's view at time t: desk, sketch moving in, sketch held still."""
    if t < 4:
        return background
    if t < 7.5:  # being pointed: jumps around
        k = int(t * 4)
        moved = photo.rotate(
            (k % 5 - 2) * 6, translate=((k % 3 - 1) * 90, (k % 4 - 2) * 50)
        )
        return Image.blend(background, moved, 0.8)
    rng = np.random.default_rng(int(t * 10))  # held still: only sensor noise
    noisy = np.asarray(photo, dtype=np.float32) + rng.normal(0, 3, (H, W, 3))
    return Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8))


def token(identity: str, room: str) -> str:
    grant = api.VideoGrants(room_join=True, room=room)
    return (
        api.AccessToken(LK_KEY, LK_SECRET)
        .with_identity(identity)
        .with_grants(grant)
        .to_jwt()
    )


async def camera_and_watcher(
    log_lines: list[str], seconds: float = 17.0
) -> FrameWatcher:
    room_name = f"sketch-{int(time.time())}"
    photo, background = sketch_photo(), desk()
    photo.save(PHOTO, quality=85)

    phone, call_side = rtc.Room(), rtc.Room()
    watcher_box: dict = {}

    @call_side.on("track_subscribed")
    def _on_track(track, publication, participant) -> None:
        if track.kind == rtc.TrackKind.KIND_VIDEO:
            grab, reader = latest_video_frame_grabber(track)
            watcher_box["w"] = FrameWatcher(grab=grab, source="camera")
            watcher_box["reader"] = reader

    await call_side.connect(LK_URL, token("pairline-call", room_name))
    await phone.connect(LK_URL, token("developer", room_name))
    source = rtc.VideoSource(W, H)
    track = rtc.LocalVideoTrack.create_video_track("camera", source)
    options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_CAMERA)
    await phone.local_participant.publish_track(track, options)

    start = time.monotonic()

    async def play() -> None:
        while (t := time.monotonic() - start) < seconds:
            rgba = frame_at(t, photo, background).convert("RGBA").tobytes()
            source.capture_frame(rtc.VideoFrame(W, H, rtc.VideoBufferType.RGBA, rgba))
            await asyncio.sleep(0.1)

    async def watch() -> None:
        while "w" not in watcher_box:
            await asyncio.sleep(0.05)
        w = watcher_box["w"]
        await asyncio.sleep(0.5)  # first frames arriving
        while (t := time.monotonic() - start) < seconds:
            before = dict(w.counts)
            wait = await w.step()
            decision = next(
                (k for k in ("sent", "same", "unstable") if w.counts[k] > before[k]),
                "changed/settling",
            )
            log_lines.append(
                f"| {t:5.1f} s | {decision} | sampled {w.counts['sampled']}, sent {w.counts['sent']} |"
            )
            await asyncio.sleep(wait)

    await asyncio.gather(play(), watch())
    await watcher_box["w"].drain()  # last description still in progress
    watcher_box["reader"].cancel()
    await phone.disconnect()
    await call_side.disconnect()
    return watcher_box["w"]


async def call(watcher: FrameWatcher, lines: list[str]) -> list[str]:
    flow_ids: list[str] = []
    async with call_llm() as llm, AgentSession(llm=llm) as session:
        agent = CallAgent(DaemonSource(DAEMON), frames={"camera": watcher})
        await session.start(agent)
        for said in ("Make the page look like this", "Yes"):
            lines.append(f"- **You:** {said}")
            result = await session.run(user_input=said)
            for e in result.events:
                kind = type(e.item).__name__
                if kind == "FunctionCall":
                    lines.append(f"  - tool `{e.item.name}` {e.item.arguments}")
                    if e.item.name == "confirm_instruction":
                        flow_ids.append(json.loads(e.item.arguments)["flow_id"])
                elif kind == "ChatMessage":
                    lines.append(f"- **Pairline:** {e.item.text_content.strip()}")
    return flow_ids


def wait_http(url: str) -> None:
    for _ in range(100):
        try:
            if httpx.get(url, timeout=0.5).is_success:
                return
        except httpx.TransportError:
            time.sleep(0.1)
    raise RuntimeError(f"{url} did not come up")


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    tmp = Path(tempfile.mkdtemp(prefix="pairline-sketch-"))
    work, db = tmp / "project", tmp / "state" / "steering.sqlite"
    work.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CLAUDE_CODE_SESSION", "PAIRLINE"))
    }
    logs = (tmp / "lk.log").open("w")
    procs = [
        subprocess.Popen([str(ROOT / ".venv/bin/livekit-server"), "--dev", "--bind", "127.0.0.1"], stdout=logs, stderr=subprocess.STDOUT),
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "pairline.daemon:app", "--host", "127.0.0.1", "--port", "7831"],
            cwd=ROOT, env={**env, "PAIRLINE_DB": str(db)}, stdout=logs, stderr=subprocess.STDOUT,
        ),
    ]  # fmt: skip
    lines = [
        "# Sketch demo: a camera photo becomes an instruction",
        "",
        (
            f"Run on {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. Camera: a LiveKit video "
            "track on a local server (desk, then the sketch moved into place, then held still). "
            "Vision and call agent: Nova 2 Lite. The call is text in place of speech."
        ),
        "",
        "![sketch](sketch-photo.jpg)",
        "",
        "## Frames sampled vs sent",
        "",
        "| time | decision | totals |",
        "|---|---|---|",
    ]
    agent = None
    try:
        wait_http(f"{DAEMON}/health")
        time.sleep(1.5)  # livekit-server
        watcher = asyncio.run(camera_and_watcher(lines))
        c = watcher.counts
        lines += ["", (f"**Sampled {c['sampled']}, sent {c['sent']}** to the vision model "
                  f"(same: {c['same']}, unstable: {c['unstable']})."), "",
                  "What Nova saw in the last frame sent:", "", f"> {watcher.latest.description}", ""]  # fmt: skip

        config = tmp / "mcp.json"
        server = {
            "type": "stdio",
            "command": str(ROOT / ".venv" / "bin" / "python"),
            "args": ["-m", "pairline.mcp_server"],
            "env": {
                "PYTHONPATH": str(ROOT),
                "PAIRLINE_DAEMON_URL": DAEMON,
                "PAIRLINE_AGENT": "claude-code",
            },
        }
        config.write_text(json.dumps({"mcpServers": {"pairline": server}}))
        tools = [
            "mcp__pairline__report_status",
            "mcp__pairline__get_guidance",
            "Read",
            "Edit",
            "Write",
            "Glob",
        ]
        agent = subprocess.Popen(
            ["claude", "-p", TASK, "--mcp-config", str(config), "--strict-mcp-config",
             "--add-dir", str(db.parent), "--allowedTools", *tools],
            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        for _ in range(240):
            sessions = httpx.get(f"{DAEMON}/sessions").json()
            if any(s["status"] for s in sessions):
                break
            time.sleep(0.5)
        lines += [
            "## The call",
            "",
            f"Agent at work: {sessions[0]['status']['summary']}",
            "",
        ]
        flow_ids = asyncio.run(call(watcher, lines))

        agent.communicate(timeout=420)
        html = (
            (work / "index.html").read_text() if (work / "index.html").exists() else ""
        )
        session = httpx.get(f"{DAEMON}/sessions").json()[0]
        lines += ["", "## What happened", ""]
        if flow_ids:
            flow = httpx.get(f"{DAEMON}/steering/{flow_ids[-1]}").json()
            instruction = flow.get("instruction", "").replace(
                str(db.parent), "<daemon state>"
            )
            lines += [f"- flow status: **{flow.get('status')}**", "- instruction delivered:", "", "```", instruction, "```",
                      f"- logged as the agent's next action: `{flow.get('outcome')}`"]  # fmt: skip
        found = {w: w in html.lower() for w in SKETCH_WORDS}
        lines += [
            f"- index.html has the sketch's text: {found}",
            f"- agent's final status: {session['status']}",
        ]
        lines += [
            "",
            "## index.html written by the agent",
            "",
            "```html",
            html.strip()[:3000],
            "```",
        ]
        REPORT.write_text("\n".join(lines) + "\n")
        print("\n".join(lines[:60]))
        print(f"\nReport: {REPORT.relative_to(ROOT)}")
        return 0 if all(found.values()) else 1
    finally:
        if agent and agent.poll() is None:
            agent.kill()
        for p in procs:
            p.terminate()
            p.wait(timeout=10)
        logs.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
