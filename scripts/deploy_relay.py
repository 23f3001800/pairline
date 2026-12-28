"""Deploy (or remove) the AWS relay: one CloudFormation stack in ap-southeast-2.

    set -a; . ./.env; set +a   # AWS_PROFILE and the rest
    uv run python scripts/deploy_relay.py          # deploy/update
    uv run python scripts/deploy_relay.py --delete # remove it all

What it does:
  1. reuses the relay tokens in .env, or makes new ones (written to .env,
     which git ignores; never printed). Only their SHA-256 hashes go to AWS.
  2. zips the Lambda code (relay_aws/handler.py + pairline/relay_protocol.py)
     and uploads it to a private S3 bucket for deploy artifacts
  3. deploys relay_aws/relay.yaml as the stack "pairline-relay"
  4. writes PAIRLINE_RELAY_URL and PAIRLINE_RELAY_WS_URL to .env
"""

import argparse
import hashlib
import io
import pathlib
import subprocess
import sys
import zipfile

import boto3

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pairline.relay_protocol import token_hash

REGION = "ap-southeast-2"
STACK = "pairline-relay"
ENV = ROOT / ".env"
AWS = str(ROOT / ".venv" / "bin" / "aws")


def read_env() -> dict:
    values = {}
    for line in ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def write_env(updates: dict) -> None:
    lines = [
        line
        for line in ENV.read_text().splitlines()
        if line.split("=", 1)[0].strip() not in updates
    ]
    lines += [f"{k}={v}" for k, v in updates.items()]
    ENV.write_text("\n".join(lines) + "\n")


def build_zip() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for src, name in [
            ("relay_aws/handler.py", "relay_handler.py"),
            ("pairline/__init__.py", "pairline/__init__.py"),
            ("pairline/relay_protocol.py", "pairline/relay_protocol.py"),
        ]:
            info = zipfile.ZipInfo(
                name, date_time=(2026, 1, 1, 0, 0, 0)
            )  # same bytes, same key
            info.external_attr = 0o644 << 16
            z.writestr(info, (ROOT / src).read_bytes())
    return out.getvalue()


def artifacts_bucket(s3, account: str) -> str:
    name = f"pairline-artifacts-{account}-{REGION}"
    try:
        s3.head_bucket(Bucket=name)
        return name
    except s3.exceptions.ClientError:
        pass
    print(f"creating private artifacts bucket {name}")
    s3.create_bucket(
        Bucket=name, CreateBucketConfiguration={"LocationConstraint": REGION}
    )
    s3.put_public_access_block(
        Bucket=name,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    s3.put_bucket_lifecycle_configuration(
        Bucket=name,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "expire-old-builds",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "Expiration": {"Days": 30},
                }
            ]
        },
    )
    return name


def delete(s3, account: str) -> None:
    cfn = boto3.client("cloudformation", region_name=REGION)
    print(f"deleting stack {STACK} ...")
    cfn.delete_stack(StackName=STACK)
    cfn.get_waiter("stack_delete_complete").wait(StackName=STACK)
    name = f"pairline-artifacts-{account}-{REGION}"
    try:
        for obj in s3.list_objects_v2(Bucket=name).get("Contents", []):
            s3.delete_object(Bucket=name, Key=obj["Key"])
        s3.delete_bucket(Bucket=name)
        print(f"deleted bucket {name}")
    except s3.exceptions.ClientError as err:
        print(f"bucket {name}: {err.response['Error']['Code']}")
    print("relay removed; PAIRLINE_RELAY_* lines are still in .env")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete", action="store_true")
    args = parser.parse_args()

    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=REGION)
    if args.delete:
        delete(s3, account)
        return

    env = read_env()
    tokens = {
        "PAIRLINE_RELAY_TOKEN": env.get("PAIRLINE_RELAY_TOKEN"),
        "PAIRLINE_RELAY_CLIENT_TOKEN": env.get("PAIRLINE_RELAY_CLIENT_TOKEN"),
    }
    if not all(tokens.values()):
        import secrets

        tokens = {k: secrets.token_urlsafe(32) for k in tokens}
        write_env(tokens)
        print("made new relay tokens (in .env)")

    code = build_zip()
    key = f"relay/{hashlib.sha256(code).hexdigest()[:16]}.zip"
    bucket = artifacts_bucket(s3, account)
    s3.put_object(Bucket=bucket, Key=key, Body=code)
    print(f"uploaded Lambda code ({len(code)} bytes) to s3://{bucket}/{key}")

    subprocess.run(
        [
            AWS, "cloudformation", "deploy",
            "--region", REGION,
            "--stack-name", STACK,
            "--template-file", str(ROOT / "relay_aws" / "relay.yaml"),
            "--capabilities", "CAPABILITY_IAM",
            "--no-fail-on-empty-changeset",
            "--parameter-overrides",
            f"CodeBucket={bucket}",
            f"CodeKey={key}",
            f"DaemonTokenSha256={token_hash(tokens['PAIRLINE_RELAY_TOKEN'])}",
            f"ClientTokenSha256={token_hash(tokens['PAIRLINE_RELAY_CLIENT_TOKEN'])}",
        ],
        check=True,
    )  # fmt: skip
    outputs = {
        o["OutputKey"]: o["OutputValue"]
        for o in boto3.client("cloudformation", region_name=REGION).describe_stacks(
            StackName=STACK
        )["Stacks"][0]["Outputs"]
    }
    write_env(
        {
            "PAIRLINE_RELAY_URL": outputs["HttpUrl"],
            "PAIRLINE_RELAY_WS_URL": outputs["WsUrl"],
        }
    )
    print(f"HTTP API (call agent): {outputs['HttpUrl']}")
    print(f"WebSocket (daemon):    {outputs['WsUrl']}")
    print("written to .env")


if __name__ == "__main__":
    main()
