"""Change detector and frame watcher: only changed, stable frames reach the model."""

import io

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageEnhance

from pairline.frames import (
    CHANGE_BITS,
    STABLE_BITS,
    ChangeDetector,
    FrameWatcher,
    distance,
    frame_hash,
    to_jpeg,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def sketch(
    boxes=((20, 20, 300, 60), (20, 90, 220, 130), (240, 90, 300, 130)),
) -> Image.Image:
    """A pen-on-paper style wireframe."""
    image = Image.new("RGB", (320, 240), "white")
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, outline="black", width=3)
    return image


def wall(shade=190) -> Image.Image:
    rng = np.random.default_rng(0)
    pixels = np.clip(rng.normal(shade, 3, (240, 320, 3)), 0, 255).astype(np.uint8)
    return Image.fromarray(pixels)


def gradient(flip=False) -> Image.Image:
    row = np.linspace(0, 255, 320, dtype=np.uint8)
    pixels = np.tile(row[::-1] if flip else row, (240, 1))
    return Image.fromarray(pixels).convert("RGB")


# ---- the hash


def noisy(image: Image.Image, sigma: float = 6) -> Image.Image:
    rng = np.random.default_rng(1)
    pixels = np.asarray(image, dtype=np.float32) + rng.normal(
        0, sigma, np.asarray(image).shape
    )
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


@pytest.mark.parametrize(
    "variant",
    [
        lambda im: noisy(im),
        lambda im: ImageEnhance.Brightness(im).enhance(0.8),
        lambda im: ImageChops.offset(im, 3, 3),
        lambda im: Image.open(io.BytesIO(to_jpeg(im, quality=40))),
    ],
    ids=["camera-noise", "less-light", "shifted-3px", "jpeg-q40"],
)
def test_the_same_sketch_stays_the_same(variant):
    original = sketch()
    assert distance(frame_hash(original), frame_hash(variant(original))) <= STABLE_BITS


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (sketch, wall),
        (sketch, lambda: sketch(((40, 150, 300, 220),))),
        (gradient, lambda: gradient(flip=True)),
        (wall, gradient),
    ],
    ids=["sketch-vs-blank-wall", "two-sketches", "two-screens", "wall-vs-screen"],
)
def test_different_pictures_are_far_apart(a, b):
    assert distance(frame_hash(a()), frame_hash(b())) > CHANGE_BITS


# ---- the detector, with a hand-driven clock


def test_first_frame_is_sent_once_it_holds_still_for_a_second():
    d = ChangeDetector()
    h = frame_hash(sketch())
    assert d.observe(h, 0.0) == "changed"
    assert d.observe(h, 0.5) == "settling"
    assert d.observe(h, 1.0) == "send"
    assert d.observe(h, 3.5) == "same"
    assert d.observe(h, 6.0) == "same"


def test_a_moving_camera_is_not_sent_until_it_settles():
    d = ChangeDetector()
    frames = [gradient(), sketch(), gradient(flip=True), sketch(((40, 150, 300, 220),))]
    decisions = [d.observe(frame_hash(f), t) for t, f in enumerate(frames)]
    assert decisions == ["changed", "unstable", "unstable", "unstable"]
    assert d.observe(frame_hash(frames[-1]), 4.0) == "send"


def test_a_brief_change_that_goes_back_is_not_sent():
    d = ChangeDetector()
    h = frame_hash(sketch())
    d.observe(h, 0)
    assert d.observe(h, 1) == "send"
    assert d.observe(frame_hash(gradient()), 3.5) == "changed"  # a hand passes by
    assert d.observe(h, 4.5) == "same"  # back to the sketch: nothing new to send


def test_next_check_is_sooner_while_a_change_settles():
    d = ChangeDetector()
    assert d.next_check_s("changed") == d.next_check_s("settling") == 1.0
    assert d.next_check_s("same", 2.5) == d.next_check_s("send", 2.5) == 2.5


# ---- the watcher: sampled vs sent


async def test_watcher_counts_sampled_vs_sent_and_keeps_the_latest_frame():
    clock = [0.0]
    scene = {"image": wall()}
    described = []

    async def grab():
        return scene["image"]

    async def describe(jpeg: bytes) -> str:
        described.append(jpeg)
        return f"description {len(described)}"

    watcher = FrameWatcher(grab=grab, describe=describe, clock=lambda: clock[0])

    async def run_for(seconds: float) -> None:
        end = clock[0] + seconds
        while clock[0] < end:
            clock[0] += await watcher.step()

    await run_for(10)  # a wall: sent once, then the same
    scene["image"] = sketch()  # the camera is pointed at a sketch
    await run_for(10)
    await watcher.drain()

    assert watcher.counts["sent"] == 2
    assert watcher.counts["sampled"] > watcher.counts["sent"] * 2
    assert watcher.latest.description == "description 2"
    assert watcher.latest.jpeg[:2] == b"\xff\xd8"  # a JPEG


async def test_a_failed_description_still_keeps_the_frame():
    async def grab():
        return sketch()

    async def broken(jpeg):
        raise RuntimeError("model down")

    clock = [0.0]
    watcher = FrameWatcher(grab=grab, describe=broken, clock=lambda: clock[0])
    for _ in range(3):
        clock[0] += await watcher.step()
    await watcher.drain()
    assert watcher.latest and "failed" in watcher.latest.description


async def test_no_frame_yet_is_not_counted():
    async def grab():
        return None

    watcher = FrameWatcher(grab=grab, describe=None)
    assert await watcher.step() == watcher.sample_s
    assert watcher.counts["sampled"] == 0


async def test_sampling_does_not_wait_for_a_slow_description():
    import asyncio

    release = asyncio.Event()

    async def grab():
        return sketch()

    async def slow(jpeg):
        await release.wait()
        return "described"

    clock = [0.0]
    watcher = FrameWatcher(grab=grab, describe=slow, clock=lambda: clock[0])
    for _ in range(4):  # the description is still running throughout
        clock[0] += await watcher.step()
    assert watcher.counts["sampled"] == 4 and watcher.counts["sent"] == 1
    assert watcher.latest is None  # not described yet
    release.set()
    await watcher.drain()
    assert watcher.latest.description == "described"
