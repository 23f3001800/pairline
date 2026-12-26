"""Amazon Bedrock (Converse API) provider. Work in progress.

Run: uv run --env-file .env python -m backend.app.providers.bedrock
"""

import boto3

if __name__ == "__main__":  # only call AWS when run directly, never on import
    client = boto3.client("bedrock-runtime", region_name="ap-southeast-2")
    reply = client.converse(
        modelId="amazon.nova-lite-v1:0",  # in-Region in Sydney
        messages=[{"role": "user", "content": [{"text": "Summarize edge caching."}]}],
    )
    print(reply["output"]["message"]["content"][0]["text"])
