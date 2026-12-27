"""The Pairline relay on AWS: API Gateway WebSocket + HTTP API + Lambda + DynamoDB.

Same protocol and allowlist as the local relay (pairline/relay_protocol.py),
so the daemon's link code is the same for both.

ws_handler (WebSocket API: the daemon's outbound link)
  $connect     check the daemon token; record this connection as the daemon's
               (a newer one replaces the older, which is told "replaced")
  $disconnect  forget the connection if it is still the current one
  $default     ping → note last_seen, answer pong (route response);
               response part → store it for the waiting HTTP call

http_handler (HTTP API: the call agent)
  check the client token and the allowlist; if the daemon pinged within
  DEAD_AFTER_S, send the request down the socket in parts and wait (polling
  DynamoDB) for every response part, then answer. 503 offline, 504 timeout.

Lambda has no timers, so "a daemon silent for 45 s is dropped" becomes: a
request is refused when the last ping is older than that.
"""

from __future__ import annotations

import base64
import json
import os
import time
import uuid

from pairline.relay_protocol import (
    DEAD_AFTER_S,
    Assembler,
    allowed,
    split,
    token_ok,
)

REQUEST_TIMEOUT_S = 25.0  # HTTP API waits at most 30 s for the Lambda
PART_TTL_S = 300
MAX_BODY = 5 * 1024 * 1024


def now() -> float:
    return time.time()


class Store:
    """DynamoDB: one item for the daemon's connection, one per response part."""

    def __init__(self, table) -> None:
        self.table = table

    def get_daemon(self) -> dict | None:
        item = self.table.get_item(
            Key={"pk": "daemon", "sk": 0}, ConsistentRead=True
        ).get("Item")
        return (
            {
                "connection_id": item["connection_id"],
                "last_seen": float(item["last_seen"]),
            }
            if item
            else None
        )

    def set_daemon(self, connection_id: str) -> None:
        from decimal import Decimal

        self.table.put_item(
            Item={
                "pk": "daemon",
                "sk": 0,
                "connection_id": connection_id,
                "last_seen": Decimal(str(round(now(), 3))),
            }
        )

    def touch(self, connection_id: str) -> bool:
        """last_seen = now, only if this is still the daemon's connection."""
        from decimal import Decimal

        from botocore.exceptions import ClientError

        try:
            self.table.update_item(
                Key={"pk": "daemon", "sk": 0},
                UpdateExpression="SET last_seen = :t",
                ConditionExpression="connection_id = :c",
                ExpressionAttributeValues={
                    ":t": Decimal(str(round(now(), 3))),
                    ":c": connection_id,
                },
            )
            return True
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def drop_daemon(self, connection_id: str) -> None:
        from botocore.exceptions import ClientError

        try:
            self.table.delete_item(
                Key={"pk": "daemon", "sk": 0},
                ConditionExpression="connection_id = :c",
                ExpressionAttributeValues={":c": connection_id},
            )
        except ClientError as err:
            if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def put_part(self, message: dict) -> None:
        self.table.put_item(
            Item={
                "pk": "resp#" + str(message["id"])[:64],
                "sk": int(message["part"]),
                "parts": int(message["parts"]),
                "data": message["data"],
                "expires": int(now() + PART_TTL_S),
            }
        )

    def parts(self, message_id: str) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        items, start = [], None
        while True:
            kwargs = {
                "KeyConditionExpression": Key("pk").eq("resp#" + message_id),
                "ConsistentRead": True,
            }
            if start:
                kwargs["ExclusiveStartKey"] = start
            page = self.table.query(**kwargs)
            items += page["Items"]
            start = page.get("LastEvaluatedKey")
            if not start:
                return items


_store: Store | None = None
_sockets = None


def store() -> Store:
    global _store
    if _store is None:
        import boto3

        _store = Store(boto3.resource("dynamodb").Table(os.environ["TABLE"]))
    return _store


def sockets():
    """API Gateway's management API, to push messages down the daemon's socket."""
    global _sockets
    if _sockets is None:
        import boto3

        _sockets = boto3.client(
            "apigatewaymanagementapi", endpoint_url=os.environ["WS_ENDPOINT"]
        )
    return _sockets


def _headers(event: dict) -> dict:
    return {k.lower(): v for k, v in (event.get("headers") or {}).items()}


def _gone(err) -> bool:
    return getattr(err, "response", {}).get("Error", {}).get("Code") == "GoneException"


# --- the daemon's WebSocket ----------------------------------------------


def ws_handler(event: dict, context=None) -> dict:
    from botocore.exceptions import ClientError

    ctx = event["requestContext"]
    route, connection_id = ctx["routeKey"], ctx["connectionId"]
    db = store()

    if route == "$connect":
        if not token_ok(
            _headers(event).get("authorization"), os.environ["DAEMON_TOKEN_SHA256"]
        ):
            print("daemon connection refused: bad token")
            return {"statusCode": 401}
        old = db.get_daemon()
        db.set_daemon(connection_id)
        if old and old["connection_id"] != connection_id:
            try:  # tell it first, so it backs off instead of fighting
                sockets().post_to_connection(
                    ConnectionId=old["connection_id"], Data=b'{"type":"replaced"}'
                )
                sockets().delete_connection(ConnectionId=old["connection_id"])
            except ClientError as err:
                if not _gone(err):
                    raise
        print("daemon connected")
        return {"statusCode": 200}

    if route == "$disconnect":
        db.drop_daemon(connection_id)
        print("daemon disconnected")
        return {"statusCode": 200}

    try:
        message = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return {"statusCode": 400}
    kind = message.get("type")
    if kind == "ping":
        if not db.touch(connection_id):
            return {"statusCode": 200, "body": '{"type":"replaced"}'}
        return {"statusCode": 200, "body": '{"type":"pong"}'}
    if kind == "response":
        try:
            if not 0 <= int(message["part"]) < int(message["parts"]) <= 250:
                return {"statusCode": 400}
            db.put_part(message)
        except (KeyError, ValueError, TypeError):
            return {"statusCode": 400}
        return {"statusCode": 200}
    return {"statusCode": 400}


# --- the call agent's HTTP API -------------------------------------------


def _json(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def http_handler(event: dict, context=None, sleep=time.sleep) -> dict:
    from botocore.exceptions import ClientError

    if not token_ok(
        _headers(event).get("authorization"), os.environ["CLIENT_TOKEN_SHA256"]
    ):
        return _json(401, {"detail": "bad token"})
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "/")
    db = store()
    daemon = db.get_daemon()
    alive = daemon is not None and now() - daemon["last_seen"] <= DEAD_AFTER_S

    if method == "GET" and path == "/relay/status":
        return _json(200, {"daemon_connected": alive})
    if not allowed(method, path):
        return _json(404, {"detail": "Not found"})
    body = None
    if method == "POST":
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        if len(raw) > MAX_BODY:
            return _json(413, {"detail": "body too large"})
        try:
            body = json.loads(raw or "null")
        except json.JSONDecodeError:
            return _json(400, {"detail": "body is not JSON"})
    if not alive:
        return _json(503, {"detail": "The laptop is not connected to the relay."})

    request_id = uuid.uuid4().hex
    try:
        for text in split(
            "request", request_id, {"method": method, "path": path, "body": body}
        ):
            sockets().post_to_connection(
                ConnectionId=daemon["connection_id"], Data=text.encode()
            )
    except ValueError:
        return _json(413, {"detail": "body too large"})
    except ClientError as err:
        if _gone(err):
            return _json(503, {"detail": "The laptop disconnected."})
        raise

    deadline, wait = now() + REQUEST_TIMEOUT_S, 0.05
    while now() < deadline:
        items = db.parts(request_id)
        if items and len(items) == int(items[0]["parts"]):
            assembler = Assembler()
            for item in items:
                reply = assembler.add(
                    {
                        "id": request_id,
                        "part": item["sk"],
                        "parts": item["parts"],
                        "data": item["data"],
                    }
                )
            return _json(int(reply.get("status", 502)), reply.get("body"))
        sleep(wait)
        wait = min(wait * 1.5, 0.3)
    return _json(504, {"detail": "The laptop didn't answer in time."})
