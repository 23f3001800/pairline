"""The Pairline call server on AWS Lambda (behind API Gateway and CloudFront).

Same app as `python -m pairline.call_server serve` (pairline/call_server.py),
with two changes for Lambda:

- Push subscriptions and ring idempotency keys live in DynamoDB (a Lambda's
  memory and disk don't last), see DynamoPushStore.
- Secrets come from SSM Parameter Store (SecureString, KMS-encrypted), read
  once per cold start: the LiveKit API secret and the VAPID private key.
  Only hashes and public values are plain environment variables.

Rate limits stay per Lambda instance (in memory). That is weak against a
determined guesser, but a call key has 144 random bits, so guessing is not a
practical attack; API Gateway throttling caps the request rate overall.
"""

from __future__ import annotations

import hashlib
import json
import os
import time

import boto3
from botocore.exceptions import ClientError

from pairline.push import KEY_TTL_S, MAX_SUBSCRIPTIONS

SECRETS = {
    "PAIRLINE_LIVEKIT_API_SECRET": "livekit-api-secret",
    "PAIRLINE_VAPID_PRIVATE_KEY": "vapid-private-key",
}


def load_secrets(ssm=None) -> None:
    prefix = os.environ.get("PAIRLINE_SSM_PREFIX", "/pairline/")
    names = {prefix + leaf: env for env, leaf in SECRETS.items()}
    ssm = ssm or boto3.client("ssm")
    reply = ssm.get_parameters(Names=list(names), WithDecryption=True)
    for param in reply["Parameters"]:
        os.environ[names[param["Name"]]] = param["Value"]


class DynamoPushStore:
    """pk "sub" / sk sha256(endpoint): a subscription; pk "ring" / sk key: sent."""

    def __init__(self, table) -> None:
        self.table = table

    @staticmethod
    def _sk(endpoint: str) -> str:
        return hashlib.sha256(endpoint.encode()).hexdigest()

    def subscriptions(self) -> list[dict]:
        items = self.table.query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": "sub"},
        )["Items"]
        items.sort(key=lambda item: int(item["added"]))
        return [json.loads(item["subscription"]) for item in items]

    def add(self, subscription: dict) -> None:
        self.table.put_item(
            Item={
                "pk": "sub",
                "sk": self._sk(subscription["endpoint"]),
                "subscription": json.dumps(subscription),
                "added": int(time.time() * 1000),
            }
        )
        subs = self.subscriptions()
        for old in subs[: max(0, len(subs) - MAX_SUBSCRIPTIONS)]:  # oldest first
            self.remove(old["endpoint"])

    def remove(self, endpoint: str) -> None:
        self.table.delete_item(Key={"pk": "sub", "sk": self._sk(endpoint)})

    def claim(self, key: str) -> bool:
        try:
            self.table.put_item(
                Item={"pk": "ring", "sk": key, "expires": int(time.time()) + KEY_TTL_S},
                ConditionExpression="attribute_not_exists(pk)",
            )
            return True
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise


def _app():
    from mangum import Mangum

    from pairline.call_server import create_app

    load_secrets()
    table = boto3.resource("dynamodb").Table(os.environ["PAIRLINE_TABLE"])
    app = create_app(push_store=DynamoPushStore(table), origins=[])
    return Mangum(app, lifespan="off", api_gateway_base_path="/")


handler = _app() if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") else None
