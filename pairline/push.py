"""Web Push for "your agent calls you": keys, subscriptions, sending.

The phone's browser gives the app a push subscription (an https endpoint at
its push service, plus encryption keys). The call server keeps it and, when
the daemon asks, sends an encrypted, VAPID-signed message there; the app's
service worker wakes up and shows a ringing notification.

Safety:
- Only endpoints at the known browser push services are accepted, so the
  server can't be made to post to an arbitrary URL.
- Each ring has an idempotency key; a key already sent is not sent again.
- The message is encrypted for the phone (RFC 8291); the push service can't
  read the reason.

    uv run python -m pairline.push keys    # make the VAPID key pair for .env
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

logger = logging.getLogger("pairline.push")

# Push services of Chrome/Android, Firefox, Safari/iOS and Edge.
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "web.push.apple.com",
    "push.apple.com",
    "notify.windows.com",
)
MAX_SUBSCRIPTIONS = 10
KEY_TTL_S = 24 * 3600  # how long a sent ring's key is remembered


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_keys() -> tuple[str, str]:
    """(private, public) VAPID keys, base64url: raw 32-byte scalar, raw point."""
    vapid = Vapid02()
    vapid.generate_keys()
    private = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    public = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return b64url(private), b64url(public)


def host_allowed(endpoint: str, hosts: tuple[str, ...] = PUSH_HOSTS) -> bool:
    url = urlparse(endpoint)
    host = (url.hostname or "").lower()
    return url.scheme == "https" and any(
        host == h or host.endswith("." + h) for h in hosts
    )


class PushStore(Protocol):
    def subscriptions(self) -> list[dict]: ...
    def add(self, subscription: dict) -> None: ...
    def remove(self, endpoint: str) -> None: ...
    def claim(self, key: str) -> bool:
        """True the first time a ring key is seen, False after."""
        ...


class MemoryPushStore:
    def __init__(self) -> None:
        self.subs: dict[str, dict] = {}
        self.keys: dict[str, float] = {}
        self.lock = threading.Lock()

    def subscriptions(self) -> list[dict]:
        with self.lock:
            return list(self.subs.values())

    def add(self, subscription: dict) -> None:
        with self.lock:
            self.subs.pop(subscription["endpoint"], None)
            self.subs[subscription["endpoint"]] = subscription
            while len(self.subs) > MAX_SUBSCRIPTIONS:  # drop the oldest
                self.subs.pop(next(iter(self.subs)))
            self._saved()

    def remove(self, endpoint: str) -> None:
        with self.lock:
            if self.subs.pop(endpoint, None) is not None:
                self._saved()

    def claim(self, key: str) -> bool:
        now = time.time()
        with self.lock:
            self.keys = {k: t for k, t in self.keys.items() if now - t < KEY_TTL_S}
            if key in self.keys:
                return False
            self.keys[key] = now
            return True

    def _saved(self) -> None:
        pass


class FilePushStore(MemoryPushStore):
    """Subscriptions kept in a JSON file (local runs); ring keys in memory."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        if path.exists():
            for sub in json.loads(path.read_text()):
                self.subs[sub["endpoint"]] = sub

    def _saved(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(list(self.subs.values())))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)


class Sender:
    """Sends one message to every subscribed phone; drops dead subscriptions."""

    def __init__(
        self, store: PushStore, private_key: str, subject: str, send=webpush
    ) -> None:
        self.store = store
        self.vapid = Vapid02.from_raw(private_key.encode())
        self.subject = subject
        self.send = send  # tests pass a fake

    def _send_one(self, sub: dict, data: str, ttl: int, urgency: str) -> bool:
        try:
            self.send(
                subscription_info=sub,
                data=data,
                vapid_private_key=self.vapid,
                vapid_claims={"sub": self.subject},
                ttl=ttl,
                headers={"Urgency": urgency},
                timeout=10,
            )
            return True
        except WebPushException as err:
            status = err.response.status_code if err.response is not None else None
            if status in (404, 410):  # the phone unsubscribed or the app was removed
                logger.info("dropping expired push subscription")
                self.store.remove(sub["endpoint"])
            else:
                logger.warning("push failed (%s)", status)
            return False

    async def send_all(self, message: dict, ttl: int, urgency: str = "high") -> int:
        data = json.dumps(message)
        results = await asyncio.gather(
            *(
                asyncio.to_thread(self._send_one, sub, data, ttl, urgency)
                for sub in self.store.subscriptions()
            )
        )
        return sum(results)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["keys"]:
        sys.exit("usage: python -m pairline.push keys")
    private, public = make_keys()
    print(f"PAIRLINE_VAPID_PRIVATE_KEY={private}")
    print(f"PAIRLINE_VAPID_PUBLIC_KEY={public}")
