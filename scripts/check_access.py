"""Verify Converse access to the Nova models from the project's selected Region.

The project can only use ap-southeast-2 (Sydney). There, Nova Micro runs
in-Region on demand, and Nova 2 Lite is offered only through the global
inference profile (AWS may serve the request from another Region).

Run: uv run --env-file .env python -m scripts.check_access
"""

import os
import sys
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

REGION = "ap-southeast-2"
MODELS = (
    ("Nova 2 Lite", "global.amazon.nova-2-lite-v1:0"),
    ("Nova Micro", "amazon.nova-micro-v1:0"),
)


def check_access(client: Any) -> bool:
    """Call each model once. Print OK or the reason it failed; True if all OK."""
    all_ok = True
    for name, model_id in MODELS:
        try:
            client.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": "Reply with OK."}]}],
                inferenceConfig={"maxTokens": 16},
            )
        except ClientError as err:
            error = err.response.get("Error", {})
            print(f"{name}: FAILED ({error.get('Code')}: {error.get('Message')})")
            all_ok = False
        except BotoCoreError as err:  # no credentials, network, expired login
            print(f"{name}: FAILED ({err})")
            all_ok = False
        else:
            print(f"{name}: OK")
    return all_ok


def main() -> None:
    session = boto3.Session(
        profile_name=os.getenv("AWS_PROFILE") or None,
        region_name=os.getenv("AWS_REGION", REGION),
    )
    if not check_access(session.client("bedrock-runtime")):
        sys.exit(1)


if __name__ == "__main__":
    main()
