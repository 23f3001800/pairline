"""Record a short real call with the Pairline call agent (both sides, mixed).

Joins a LiveKit room as "developer", waits for the agent's greeting, asks a
spoken question (synthesized with Polly), and records everything for
DURATION_S seconds to an Opus file in docs/.

Needs livekit-server --dev, the daemon and the call agent running:
    LIVEKIT_URL=ws://127.0.0.1:7880 LIVEKIT_API_KEY=devkey LIVEKIT_API_SECRET=secret \
        uv run --env-file .env python -m scripts.record_call "What is my agent doing?"
"""

import asyncio
import os
import subprocess
import sys
import time
import uuid
import wave
from pathlib import Path

import boto3
import numpy as np
from livekit import rtc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pairline.call_server import call_token

RATE = 48000
DURATION_S = 30
QUESTION_AT_S = 7.0  # after the greeting
OUT = Path(__file__).resolve().parent.parent / "docs" / "pairline-call-demo.ogg"


def polly_pcm(text: str) -> np.ndarray:
    polly = boto3.client("polly", region_name=os.getenv("AWS_REGION", "ap-southeast-2"))
    audio = polly.synthesize_speech(
        Text=text,
        VoiceId="Matthew",
        Engine="neural",
        OutputFormat="pcm",
        SampleRate="16000",
    )["AudioStream"].read()
    pcm16k = np.frombuffer(audio, dtype=np.int16)
    return np.repeat(pcm16k, 3)  # 16 kHz -> 48 kHz (simple, fine for speech)


async def main(question: str) -> tuple[np.ndarray, list]:
    url = os.environ["LIVEKIT_URL"]
    room_name = f"pairline-demo-{uuid.uuid4().hex[:6]}"
    token = call_token(  # brings the Pairline agent (explicit dispatch) into the room
        os.environ["LIVEKIT_API_KEY"],
        os.environ["LIVEKIT_API_SECRET"],
        room_name,
        identity="developer",
    )
    mix = np.zeros(RATE * DURATION_S, dtype=np.int32)
    start = time.monotonic()

    def place(samples: np.ndarray, at_s: float) -> None:
        i = int(at_s * RATE)
        if i < len(mix):
            chunk = samples[: len(mix) - i]
            mix[i : i + len(chunk)] += chunk

    room = rtc.Room()
    readers: list[asyncio.Task] = []

    async def read_agent(track: rtc.Track) -> None:
        async for event in rtc.AudioStream(track, sample_rate=RATE, num_channels=1):
            frame = event.frame
            samples = np.frombuffer(frame.data, dtype=np.int16).astype(np.int32)
            # place by arrival time, minus the frame's own length
            place(samples, time.monotonic() - start - frame.duration)

    @room.on("track_subscribed")
    def _on_track(track, _pub, participant) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            print(f"recording {participant.identity}", flush=True)
            readers.append(asyncio.create_task(read_agent(track)))

    transcript: list[tuple[float, str, str]] = []

    async def read_text(reader, participant_identity: str) -> None:
        text = await reader.read_all()
        if (
            text.strip()
            and reader.info.attributes.get("lk.transcription_final") != "false"
        ):
            transcript.append(
                (time.monotonic() - start, participant_identity, text.strip())
            )

    room.register_text_stream_handler(
        "lk.transcription",
        lambda reader, who: readers.append(asyncio.create_task(read_text(reader, who))),
    )

    await room.connect(url, token)
    source = rtc.AudioSource(RATE, 1)
    track = rtc.LocalAudioTrack.create_audio_track("mic", source)
    await room.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    )

    voice = polly_pcm(question)
    frame_len = RATE // 100  # 10 ms frames
    silence = np.zeros(frame_len, dtype=np.int16)

    async def speak() -> None:
        # Keep the mic stream alive with silence; speak the question on time.
        i, asked = 0, False
        while time.monotonic() - start < DURATION_S:
            now = time.monotonic() - start
            if not asked and now >= QUESTION_AT_S:
                print(f"asking: {question}", flush=True)
                place(voice.astype(np.int32), now)
                for j in range(0, len(voice), frame_len):
                    chunk = voice[j : j + frame_len]
                    chunk = np.pad(chunk, (0, frame_len - len(chunk)))
                    await source.capture_frame(
                        rtc.AudioFrame(chunk.tobytes(), RATE, 1, frame_len)
                    )
                asked = True
            else:
                await source.capture_frame(
                    rtc.AudioFrame(silence.tobytes(), RATE, 1, frame_len)
                )
            i += 1

    await speak()
    for r in readers:
        r.cancel()
    await room.disconnect()

    return mix, transcript


def save(mix: np.ndarray, transcript: list, question: str) -> None:
    """Write the mixed call as Opus (ffmpeg) plus a text transcript."""
    wav = OUT.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.clip(mix, -32768, 32767).astype(np.int16).tobytes())
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(wav),
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            str(OUT),
        ],
        check=True,
    )
    wav.unlink()
    lines = [
        f"# Pairline demo call ({DURATION_S} s)",
        "",
        f'Audio: `{OUT.name}`. You asked (Polly voice): "{question}" at {QUESTION_AT_S:.0f} s.',
        "",
    ]
    lines += [f"- {at:4.1f} s, {who}: {text}" for at, who, text in sorted(transcript)]
    OUT.with_suffix(".md").write_text("\n".join(lines) + "\n")
    print(f"saved {OUT} ({OUT.stat().st_size // 1024} KB)")
    print("\n".join(lines[4:]))


if __name__ == "__main__":
    question = sys.argv[1] if len(sys.argv) > 1 else "What is my agent doing?"
    save(*asyncio.run(main(question)), question)
