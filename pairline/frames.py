"""Screen share and camera frames: send a frame to the vision model only when it matters.

You share your screen or point your phone camera at a sketch or a UI bug.
Sending every frame to a model would be slow and costly, so:

  1. Sample a frame every SAMPLE_S (2.5 s).
  2. Hash it (a 512-bit perceptual fingerprint, frame_hash: similar pictures
     have hashes a few bits apart, even after light, noise or small shifts).
  3. If it hasn't changed since the last frame sent, stop there ("same").
  4. If it has changed, check again STABLE_S (1 s) later. Still the same
     picture? Then it's stable: send it ("send"). Moved again? Wait more
     ("unstable"): the camera is still being pointed.
  5. A sent frame is described by Nova 2 Lite (or Gemini) and kept as the
     "latest frame", which an instruction can attach ("make it look like this").

The watcher logs frames sampled vs sent.
"""

import asyncio
import io
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFilter

logger = logging.getLogger("pairline.frames")

SAMPLE_S = 2.5
STABLE_S = 1.0
CHANGE_BITS = 40  # of 512: further apart than this is a different picture
STABLE_BITS = 24  # this close or closer: the same picture held still
VISION_MODEL = os.getenv("PAIRLINE_VISION_MODEL", "global.amazon.nova-2-lite-v1:0")
MAX_SIDE = 1024  # downscale before sending to the model


HASH_GRID = 16
HASH_BLUR = (
    0.03  # blur radius as a fraction of the width: thin pen lines survive downscaling
)
INK_SIGMA = 0.6  # how far from the frame's mean brightness counts as dark or light
MIN_SPREAD = 8.0  # a blank wall has almost no contrast: don't amplify its noise


def frame_hash(image: Image.Image) -> int:
    """512-bit perceptual hash, made for sketches and screens.

    Blur, shrink to 16x16, then for each cell two bits: clearly darker than the
    frame's average (ink) and clearly lighter. Measured on test pictures: the same
    picture under camera noise, 20% less light or a 3-pixel shift stays within
    8 bits; a different sketch, a blank wall or another screen is 160+ bits away.
    (A plain 64-bit dHash could not tell a pen sketch from a blank wall.)
    """
    gray = image.convert("L").filter(ImageFilter.GaussianBlur(image.width * HASH_BLUR))
    cells = np.asarray(
        gray.resize((HASH_GRID, HASH_GRID), Image.Resampling.BOX), dtype=np.float32
    )
    z = (cells - cells.mean()) / max(float(cells.std()), MIN_SPREAD)
    bits = np.concatenate([(z < -INK_SIGMA).flatten(), (z > INK_SIGMA).flatten()])
    return int("".join("1" if b else "0" for b in bits), 2)


def distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


class ChangeDetector:
    """Decides, frame by frame, whether to send. Pure logic: easy to test.

    observe() returns one of:
      "same"      no change since the last frame sent
      "changed"   a new picture; check again after stable_s
      "settling"  the new picture held still, but not for stable_s yet
      "unstable"  the picture moved again; the wait starts over
      "send"      changed and stable for stable_s: send this frame
    """

    def __init__(
        self,
        change_bits: int = CHANGE_BITS,
        stable_bits: int = STABLE_BITS,
        stable_s: float = STABLE_S,
    ) -> None:
        self.change_bits, self.stable_bits, self.stable_s = (
            change_bits,
            stable_bits,
            stable_s,
        )
        self.last_sent: int | None = None
        self.candidate: tuple[int, float] | None = None  # (hash, first seen at)

    def observe(self, h: int, t: float) -> str:
        if self.candidate is None:
            if (
                self.last_sent is not None
                and distance(h, self.last_sent) <= self.change_bits
            ):
                return "same"
            self.candidate = (h, t)
            return "changed"
        first_hash, since = self.candidate
        if distance(h, first_hash) > self.stable_bits:
            # Moved again. Back to the picture we already sent? Then nothing new.
            if (
                self.last_sent is not None
                and distance(h, self.last_sent) <= self.change_bits
            ):
                self.candidate = None
                return "same"
            self.candidate = (h, t)
            return "unstable"
        if t - since >= self.stable_s:
            self.last_sent, self.candidate = h, None
            return "send"
        return "settling"

    def next_check_s(self, decision: str, sample_s: float = SAMPLE_S) -> float:
        """While a change settles, look again sooner than the normal sample."""
        if decision in ("changed", "settling", "unstable"):
            return self.stable_s
        return sample_s


def to_jpeg(image: Image.Image, max_side: int = MAX_SIDE, quality: int = 80) -> bytes:
    image = image.convert("RGB")
    image.thumbnail((max_side, max_side))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality)
    return out.getvalue()


VISION_PROMPT = (
    "This is a frame from a developer's camera or screen share, shown to their "
    "coding agent. If it is a UI sketch, mockup or screenshot, describe the layout "
    "precisely: every element top to bottom, its text, and colours. If it shows a "
    "bug or error, say what looks wrong and quote any error text. Describe only "
    "what you can see. At most 6 short sentences."
)


async def describe_nova(jpeg: bytes) -> str:
    import boto3
    from botocore.config import Config

    def call() -> str:
        client = boto3.client(
            "bedrock-runtime",
            region_name=os.getenv("AWS_REGION", "ap-southeast-2"),
            config=Config(read_timeout=30, retries={"max_attempts": 2}),
        )
        response = client.converse(
            modelId=VISION_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": "jpeg", "source": {"bytes": jpeg}}},
                        {"text": VISION_PROMPT},
                    ],
                }
            ],
            inferenceConfig={"maxTokens": 300, "temperature": 0},
        )
        return response["output"]["message"]["content"][0]["text"].strip()

    return await asyncio.to_thread(call)


async def describe_gemini(jpeg: bytes) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    response = await client.aio.models.generate_content(
        model=os.getenv("PAIRLINE_GEMINI_MODEL", "gemini-3.5-flash-lite"),
        contents=[
            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"),
            VISION_PROMPT,
        ],
    )
    return (response.text or "").strip()


def default_describer() -> Callable[[bytes], Awaitable[str]]:
    return (
        describe_gemini if os.getenv("PAIRLINE_VISION") == "gemini" else describe_nova
    )


@dataclass
class Frame:
    jpeg: bytes
    description: str
    taken_at: float
    source: str  # "camera" or "screen"
    flagged: bool = False  # its text looked like a prompt attack: don't attach


@dataclass
class FrameWatcher:
    """Samples frames from a grab() function and keeps the latest one sent."""

    grab: Callable[[], Awaitable[Image.Image | None]]
    describe: Callable[[bytes], Awaitable[str]] = field(
        default_factory=default_describer
    )
    source: str = "camera"
    # Optional pairline.guard.Guard: the description (the text read off the
    # screen or paper) is checked before anyone reads it.
    guard: object | None = None
    sample_s: float = SAMPLE_S
    detector: ChangeDetector = field(default_factory=ChangeDetector)
    clock: Callable[[], float] = time.monotonic
    latest: Frame | None = None
    counts: dict = field(
        default_factory=lambda: {"sampled": 0, "sent": 0, "same": 0, "unstable": 0}
    )
    _pending: set = field(default_factory=set, repr=False)

    async def step(self) -> float:
        """Look at one frame. Returns seconds until the next look."""
        image = await self.grab()
        if image is None:
            return self.sample_s
        self.counts["sampled"] += 1
        decision = self.detector.observe(frame_hash(image), self.clock())
        if decision in ("same", "unstable"):
            self.counts[decision] += 1
        if decision == "send":
            self.counts["sent"] += 1
            # Describe in the background: sampling must not stop for ~5 s
            # while the model looks at the picture.
            task = asyncio.create_task(
                self._describe_and_keep(to_jpeg(image), self.clock())
            )
            self._pending.add(task)
            task.add_done_callback(self._pending.discard)
        logger.info(
            "%s frames: sampled %d, sent %d (%s)",
            self.source, self.counts["sampled"], self.counts["sent"], decision,
        )  # fmt: skip
        return self.detector.next_check_s(decision, self.sample_s)

    async def _describe_and_keep(self, jpeg: bytes, taken_at: float) -> None:
        try:
            description = await self.describe(jpeg)
        except Exception:
            logger.exception("frame description failed")
            description = "(no description: the vision model call failed)"
        flagged = False
        if self.guard is not None:
            verdict = await self.guard.check(description, "INPUT")
            # Flagged also when the check couldn't run: the picture itself
            # would then reach the coding agent unchecked.
            flagged = verdict.attack or (self.guard.enabled and not verdict.checked)
            description = verdict.text
            if verdict.masked:
                logger.info("frame text: masked %s", ", ".join(verdict.masked))
        if self.latest is None or taken_at >= self.latest.taken_at:  # newest wins
            self.latest = Frame(jpeg, description, taken_at, self.source, flagged)
        logger.info("frame described (%s): %s", self.source, description[:120])

    async def drain(self) -> None:
        """Wait for descriptions still in progress."""
        while self._pending:
            await asyncio.gather(*list(self._pending))

    async def run(self) -> None:
        while True:
            await asyncio.sleep(await self.step())


def latest_video_frame_grabber(
    track,
) -> tuple[Callable[[], Awaitable[Image.Image | None]], asyncio.Task]:
    """Keep the newest frame of a LiveKit video track; grab() returns it as an image.

    Returns (grab, reader_task). Cancel the task when the track goes away.
    """
    from livekit import rtc

    newest: dict = {}

    async def reader() -> None:
        async for event in rtc.VideoStream(track, format=rtc.VideoBufferType.RGBA):
            newest["frame"] = event.frame

    async def grab() -> Image.Image | None:
        frame = newest.get("frame")
        if frame is None:
            return None
        return Image.frombytes("RGBA", (frame.width, frame.height), bytes(frame.data))

    return grab, asyncio.create_task(reader())
