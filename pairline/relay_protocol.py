"""The relay protocol, shared by the daemon, the local relay and the AWS relay.

No third-party imports: this file also runs inside AWS Lambda.

Messages are JSON. Small control messages go as they are:
  daemon → relay  {"type": "ping"}
  relay → daemon  {"type": "pong"}
  relay → daemon  {"type": "replaced"}   another daemon took over this token
Requests and responses are split into parts so no WebSocket message exceeds
API Gateway's limits (32 KB a frame, 128 KB a message):
  {"type": "request" | "response", "id", "part": i, "parts": n, "data": "..."}
where joining every part's data in order gives the JSON of
  request:  {"method", "path", "body"}
  response: {"status", "body"}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re

HEARTBEAT_S = 15.0
DEAD_AFTER_S = 45.0
PART_CHARS = 24_000  # under API Gateway's 32 KB frame limit, JSON overhead included
MAX_PARTS = 250  # 6 MB: a 3 MB camera frame, base64-encoded, fits
MAX_MESSAGE = 8 * 1024 * 1024

# What the call agent may ask the laptop for. Everything else (answering the
# agent's questions, raw instructions, the debug dump) stays local-only.
ALLOWED = [
    ("GET", re.compile(r"/health")),
    ("GET", re.compile(r"/sessions")),
    ("GET", re.compile(r"/sessions/[A-Za-z0-9_.-]{1,100}/diff")),
    ("GET", re.compile(r"/activity/after/\d{1,12}")),
    ("POST", re.compile(r"/steering")),
    ("GET", re.compile(r"/steering/[A-Za-z0-9_-]{1,100}")),
    ("POST", re.compile(r"/steering/[A-Za-z0-9_-]{1,100}/confirm")),
    ("GET", re.compile(r"/calls/[a-f0-9]{12}")),
    ("POST", re.compile(r"/calls/[a-f0-9]{12}/answer")),
    ("GET", re.compile(r"/approvals")),
    ("POST", re.compile(r"/approvals/approval-[A-Za-z0-9_.:-]{1,100}/decide")),
]


def allowed(method: str, path: str) -> bool:
    return any(m == method and p.fullmatch(path) for m, p in ALLOWED)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_ok(header: str | None, expected_sha256: str | None) -> bool:
    """Constant-time check of an "Authorization: Bearer <token>" header."""
    if not header or not expected_sha256 or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(token_hash(header[7:]), expected_sha256.lower())


def split(kind: str, message_id: str, payload: dict) -> list[str]:
    """A request or response as WebSocket messages of at most PART_CHARS data."""
    data = json.dumps(payload, separators=(",", ":"))
    chunks = [data[i : i + PART_CHARS] for i in range(0, len(data), PART_CHARS)] or [""]
    if len(chunks) > MAX_PARTS:
        raise ValueError(f"message too large: {len(data)} characters")
    return [
        json.dumps(
            {
                "type": kind,
                "id": message_id,
                "part": i,
                "parts": len(chunks),
                "data": c,
            },
            separators=(",", ":"),
        )
        for i, c in enumerate(chunks)
    ]


class Assembler:
    """Collects parts; returns the whole payload when the last one arrives."""

    def __init__(self, max_open: int = 100) -> None:
        self.open: dict[str, dict[int, str]] = {}
        self.max_open = max_open

    def add(self, message: dict) -> dict | None:
        message_id, part, parts = (
            message["id"],
            int(message["part"]),
            int(message["parts"]),
        )
        if not 0 < parts <= MAX_PARTS or not 0 <= part < parts:
            raise ValueError("bad part numbers")
        if message_id not in self.open and len(self.open) >= self.max_open:
            self.open.pop(next(iter(self.open)))  # drop the oldest unfinished one
        got = self.open.setdefault(message_id, {})
        got[part] = message["data"]
        if len(got) < parts:
            return None
        del self.open[message_id]
        return json.loads("".join(got[i] for i in range(parts)))
