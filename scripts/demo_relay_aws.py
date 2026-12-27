"""Live demo against the deployed AWS relay (scripts/deploy_relay.py first).

    set -a; . ./.env; set +a
    AWS_PROFILE=chime uv run python scripts/demo_relay_aws.py

The daemon runs here and links out to the WebSocket API; the call agent
(Nova 2 Lite, text mode) reaches it only through the HTTP API. Steps:
  1. ask what the agent is doing
  2. send a ~1 MB camera frame with an instruction (many parts each way)
  3. AWS drops the daemon's connection (DeleteConnection); time the reconnect
  4. ask again
Writes docs/relay-aws-demo.md.
"""

import asyncio
import base64
import io
import os
import pathlib
import re
import sys
import time

import boto3
import httpx
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from demo_relay import LOGS, ask, start, stop, wait_http

from pairline.sources import DaemonSource

DAEMON = "http://127.0.0.1:7841"
RELAY = os.environ["PAIRLINE_RELAY_URL"]
WS_URL = os.environ["PAIRLINE_RELAY_WS_URL"]
CLIENT_TOKEN = os.environ["PAIRLINE_RELAY_CLIENT_TOKEN"]
HEADERS = {"Authorization": f"Bearer {CLIENT_TOKEN}"}


async def relay_connected() -> bool:
    async with httpx.AsyncClient(headers=HEADERS, timeout=10) as c:
        return (await c.get(f"{RELAY}/relay/status")).json()["daemon_connected"]


def daemon_connection_id() -> str:
    table = boto3.resource("dynamodb", region_name="ap-southeast-2").Table(
        boto3.client(
            "cloudformation", region_name="ap-southeast-2"
        ).describe_stack_resource(
            StackName="pairline-relay", LogicalResourceId="Table"
        )["StackResourceDetail"]["PhysicalResourceId"]
    )
    return table.get_item(Key={"pk": "daemon", "sk": 0}, ConsistentRead=True)["Item"][
        "connection_id"
    ]


def camera_frame() -> tuple[dict, int]:
    image = Image.effect_noise((1024, 768), 90).convert("RGB")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=92)
    jpeg = out.getvalue()
    return {
        "jpeg_b64": base64.b64encode(jpeg).decode(),
        "description": "A pen sketch of a notes app: a title, a search box, three rows.",
        "source": "camera",
    }, len(jpeg)


async def main() -> None:
    env = {
        **os.environ,
        "PAIRLINE_PORT": "7841",
        "PAIRLINE_DB": str(LOGS / "aws-steering.sqlite"),
        "PAIRLINE_STEER_PARSER": "rules",
    }
    (LOGS / "daemon.log").unlink(missing_ok=True)
    daemon = start("daemon", ["-m", "pairline.daemon"], env)
    sections = []
    try:
        await wait_http(f"{DAEMON}/health")
        async with httpx.AsyncClient(base_url=DAEMON) as c:
            await c.post(
                "/sessions/demo-aws/status",
                json={
                    "agent": "claude-code",
                    "step": "coding",
                    "summary": "Building the notes page; header and search box done, list next.",
                },
            )
        t0 = time.monotonic()
        while not await relay_connected():
            await asyncio.sleep(0.3)
        sections.append(
            f"Daemon linked to the WebSocket API in {time.monotonic() - t0:.1f} s."
        )

        r = await ask("What is my agent doing?", CLIENT_TOKEN, RELAY)
        sections.append(("1. Question through the AWS relay", r))

        frame, size = camera_frame()
        source = DaemonSource(RELAY, token=CLIENT_TOKEN)
        t1 = time.monotonic()
        flow = await source.steer("make the list look like this", None, frame)
        took = time.monotonic() - t1
        parts = -(-len(frame["jpeg_b64"]) // 24_000)
        saved = pathlib.Path(flow["attachment"]["path"]).stat().st_size
        sections.append(
            f"2. A {size // 1024} KB camera JPEG went up with the instruction in about "
            f"{parts} parts, in {took:.1f} s; the daemon saved {saved // 1024} KB "
            f"({'identical size' if saved == size else 'SIZE DIFFERS'}). Read-back: "
            f'"{flow["read_back"]}"'
        )

        api = boto3.client(
            "apigatewaymanagementapi",
            region_name="ap-southeast-2",
            endpoint_url=WS_URL.replace("wss://", "https://"),
        )
        api.delete_connection(ConnectionId=daemon_connection_id())
        t2 = time.monotonic()
        while await relay_connected():  # until the dropped link is noticed
            await asyncio.sleep(0.2)
        while not await relay_connected():
            await asyncio.sleep(0.2)
        sections.append(
            f"3. AWS dropped the daemon's connection (DeleteConnection); the link was "
            f"back {time.monotonic() - t2:.1f} s later."
        )
        r = await ask("Is it still coding?", CLIENT_TOKEN, RELAY)
        sections.append(("4. Question after the reconnect", r))
    finally:
        stop(daemon)

    link_log = [
        re.sub(r"^\S+ \S+ ", "", line).replace(WS_URL, "wss://<ws-api>/live")
        for line in (LOGS / "daemon.log").read_text().splitlines()
        if "relay_link" in line
    ]
    lines = [
        "# Relay demo on AWS (ap-southeast-2)",
        "",
        "The daemon runs on the laptop and links out to API Gateway (WebSocket);",
        "the call agent (Nova 2 Lite, text mode) reaches it only through the HTTP",
        "API, via Lambda and DynamoDB. Produced by `scripts/demo_relay_aws.py`.",
        "",
    ]
    for s in sections:
        if isinstance(s, str):
            lines += [f"- {s}", ""]
        else:
            title, r = s
            lines += [
                f"## {title}",
                "",
                f"- Asked: {r['question']}",
                f"- Tools: {', '.join(r['calls'])}",
                f"- Tool result: {' / '.join(r['outputs'])[:300]}",
                f"- Reply ({r['seconds']} s): {r['reply']}",
                "",
            ]
    lines += ["## Daemon link log", "", "```", *link_log, "```", ""]
    (ROOT / "docs" / "relay-aws-demo.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
