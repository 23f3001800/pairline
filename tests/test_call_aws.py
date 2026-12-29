"""The call server on Lambda: DynamoDB store, SSM secrets, API Gateway events."""

import base64
import json

import pytest
from botocore.exceptions import ClientError

from call_aws.handler import DynamoPushStore, load_secrets
from pairline.push import MAX_SUBSCRIPTIONS


class FakeTable:
    """Just enough of a boto3 DynamoDB Table for DynamoPushStore."""

    def __init__(self) -> None:
        self.items: dict[tuple, dict] = {}

    def put_item(self, Item, ConditionExpression=None):
        key = (Item["pk"], Item["sk"])
        if ConditionExpression and key in self.items:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem"
            )
        self.items[key] = Item

    def delete_item(self, Key):
        self.items.pop((Key["pk"], Key["sk"]), None)

    def query(self, KeyConditionExpression, ExpressionAttributeValues):
        pk = ExpressionAttributeValues[":pk"]
        return {"Items": [i for (p, _), i in self.items.items() if p == pk]}


def sub(n: int) -> dict:
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{n}",
        "keys": {"p256dh": "B" + "A" * 86, "auth": "A" * 22},
    }


def test_subscriptions_are_kept_newest_last_and_capped():
    store = DynamoPushStore(FakeTable())
    for n in range(MAX_SUBSCRIPTIONS + 2):
        store.add(sub(n))
    endpoints = [s["endpoint"] for s in store.subscriptions()]
    assert len(endpoints) == MAX_SUBSCRIPTIONS
    assert endpoints[-1].endswith(f"/{MAX_SUBSCRIPTIONS + 1}")
    assert not any(e.endswith("/0") for e in endpoints)  # the oldest went

    store.remove(sub(MAX_SUBSCRIPTIONS + 1)["endpoint"])
    assert len(store.subscriptions()) == MAX_SUBSCRIPTIONS - 1


def test_a_ring_key_is_claimed_once_and_expires():
    table = FakeTable()
    store = DynamoPushStore(table)
    assert store.claim("abc:ring:1") is True
    assert store.claim("abc:ring:1") is False
    assert table.items[("ring", "abc:ring:1")]["expires"] > 0


def test_secrets_come_from_ssm(monkeypatch):
    class FakeSsm:
        def get_parameters(self, Names, WithDecryption):
            assert WithDecryption
            return {
                "Parameters": [{"Name": n, "Value": f"value-of-{n}"} for n in Names]
            }

    monkeypatch.delenv("PAIRLINE_VAPID_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("PAIRLINE_LIVEKIT_API_SECRET", raising=False)
    load_secrets(FakeSsm())
    import os

    assert (
        os.environ["PAIRLINE_VAPID_PRIVATE_KEY"]
        == "value-of-/pairline/vapid-private-key"
    )
    assert os.environ["PAIRLINE_LIVEKIT_API_SECRET"].endswith("livekit-api-secret")


def api_event(
    method: str, path: str, body: dict | None = None, token: str = ""
) -> dict:
    raw = json.dumps(body or {}).encode()
    return {
        "version": "2.0",
        "routeKey": "ANY /api/{proxy+}",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
        },
        "requestContext": {
            "http": {
                "method": method,
                "path": path,
                "sourceIp": "203.0.113.9",
                "protocol": "HTTP/1.1",
            },
            "stage": "$default",
        },
        "body": base64.b64encode(raw).decode(),
        "isBase64Encoded": True,
    }


def test_api_gateway_events_reach_the_call_server(monkeypatch):
    import asyncio

    from mangum import Mangum

    # Lambda has a current event loop; other tests may have closed this one.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: loop)

    from pairline.call_server import create_app
    from pairline.relay_protocol import token_hash

    monkeypatch.setenv("PAIRLINE_LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("PAIRLINE_LIVEKIT_API_KEY", "key")
    monkeypatch.setenv(
        "PAIRLINE_LIVEKIT_API_SECRET", "secret-secret-secret-secret-1234"
    )
    app = create_app(
        token_hash("call-key"), [], push_store=DynamoPushStore(FakeTable())
    )
    handler = Mangum(app, lifespan="off", api_gateway_base_path="/")

    ok = handler(api_event("POST", "/api/token", token="call-key"), None)
    wrong = handler(api_event("POST", "/api/token", token="nope"), None)
    health = handler(api_event("GET", "/api/health"), None)
    assert ok["statusCode"] == 200 and "participant_token" in json.loads(ok["body"])
    assert wrong["statusCode"] == 401
    assert json.loads(health["body"]) == {"ok": True}


@pytest.fixture(autouse=True)
def no_aws(monkeypatch):
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
