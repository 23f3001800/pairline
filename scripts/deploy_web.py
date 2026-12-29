"""Deploy (or remove) the Pairline app and call server on AWS.

    set -a; . ./.env; set +a
    uv run python scripts/deploy_web.py           # deploy or update
    uv run python scripts/deploy_web.py --delete  # remove it all

One CloudFormation stack (call_aws/web.yaml) in ap-southeast-2: the app in a
private S3 bucket behind CloudFront (https), the call server on Lambda at the
same address under /api, DynamoDB for push subscriptions and ring keys.

What it does:
  1. makes what is missing and keeps it in .env (never printed): a call key
     (you type it into the app), the daemon's ring token, VAPID keys
  2. stores the LiveKit API secret and the VAPID private key in SSM Parameter
     Store as SecureString (encrypted with the AWS managed key)
  3. builds the Lambda bundle for arm64 / Python 3.13 and uploads it
  4. deploys the stack
  5. builds the app for that address, uploads it, refreshes CloudFront
  6. writes PAIRLINE_WEB_URL and PAIRLINE_RING_URL to .env (the daemon rings
     through the hosted call server from then on)

LiveKit: LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET from .env must be
a LiveKit Cloud project (wss://), so your phone can reach it.
"""

import argparse
import hashlib
import importlib.metadata
import io
import mimetypes
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile

import boto3

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from deploy_relay import AWS, REGION, artifacts_bucket, read_env, write_env

from pairline.push import make_keys
from pairline.relay_protocol import token_hash

STACK = "pairline-web"
SSM_PREFIX = "/pairline/"
APP_DIR = ROOT / "pairline-app"
PNPM = str(ROOT / ".venv" / "node-tools" / "node_modules" / ".bin" / "pnpm")
# Lambda bundle: these and their dependencies (boto3 is in the runtime).
BUNDLE = ["fastapi", "pydantic", "livekit-api", "pywebpush", "mangum==0.19.0"]
CODE = [
    "pairline/__init__.py",
    "pairline/call_server.py",
    "pairline/push.py",
    "pairline/relay_protocol.py",
    "call_aws/__init__.py",
    "call_aws/handler.py",
]


def ensure_keys(env: dict) -> dict:
    made = {}
    if not env.get("PAIRLINE_CALL_KEY"):
        made["PAIRLINE_CALL_KEY"] = secrets.token_urlsafe(18)
    if not env.get("PAIRLINE_RING_TOKEN"):
        made["PAIRLINE_RING_TOKEN"] = secrets.token_urlsafe(32)
    if not env.get("PAIRLINE_VAPID_PRIVATE_KEY"):
        private, public = make_keys()
        made["PAIRLINE_VAPID_PRIVATE_KEY"] = private
        made["PAIRLINE_VAPID_PUBLIC_KEY"] = public
    if made:
        write_env(made)
        print(f"made and saved in .env (not printed): {', '.join(made)}")
    return env | made


def put_secrets(env: dict) -> None:
    ssm = boto3.client("ssm", region_name=REGION)
    for leaf, value in (
        ("livekit-api-secret", env["LIVEKIT_API_SECRET"]),
        ("vapid-private-key", env["PAIRLINE_VAPID_PRIVATE_KEY"]),
    ):
        ssm.put_parameter(
            Name=SSM_PREFIX + leaf, Value=value, Type="SecureString", Overwrite=True
        )
    print(f"secrets stored in SSM under {SSM_PREFIX} (SecureString)")


def pinned(spec: str) -> str:
    if "==" in spec:
        return spec
    return f"{spec}=={importlib.metadata.version(spec)}"  # what the tests ran with


def build_bundle() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "uv", "pip", "install", "--quiet",
                "--target", tmp,
                "--python-platform", "aarch64-manylinux2014",
                "--python-version", "3.13",
                "--only-binary", ":all:",
                *[pinned(s) for s in BUNDLE],
            ],
            check=True,
        )  # fmt: skip
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            files = [
                (p, p.relative_to(tmp).as_posix())
                for p in sorted(pathlib.Path(tmp).rglob("*"))
            ]
            files += [(ROOT / name, name) for name in CODE]
            for path, name in files:
                if (
                    path.is_dir()
                    or "__pycache__" in name
                    or name.startswith(("boto3/", "botocore/"))
                ):
                    continue
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, path.read_bytes())
        return out.getvalue()


def deploy_stack(env: dict, bucket: str, key: str) -> dict:
    subprocess.run(
        [
            AWS, "cloudformation", "deploy",
            "--region", REGION,
            "--stack-name", STACK,
            "--template-file", str(ROOT / "call_aws" / "web.yaml"),
            "--capabilities", "CAPABILITY_IAM",
            "--no-fail-on-empty-changeset",
            "--parameter-overrides",
            f"CodeBucket={bucket}",
            f"CodeKey={key}",
            f"LiveKitUrl={env['LIVEKIT_URL']}",
            f"LiveKitApiKey={env['LIVEKIT_API_KEY']}",
            f"CallKeySha256={token_hash(env['PAIRLINE_CALL_KEY'])}",
            f"RingTokenSha256={token_hash(env['PAIRLINE_RING_TOKEN'])}",
            f"VapidPublicKey={env['PAIRLINE_VAPID_PUBLIC_KEY']}",
            f"SsmPrefix={SSM_PREFIX}",
        ],
        check=True,
    )  # fmt: skip
    stack = boto3.client("cloudformation", region_name=REGION).describe_stacks(
        StackName=STACK
    )["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}


def build_app() -> pathlib.Path:
    subprocess.run(
        [PNPM, "build"],
        cwd=APP_DIR,
        env={
            **os.environ,
            "NEXT_PUBLIC_PAIRLINE_API_URL": "/api",
            "NEXT_TELEMETRY_DISABLED": "1",
        },
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return APP_DIR / "out"


def upload_app(out: pathlib.Path, bucket: str) -> None:
    s3 = boto3.client("s3", region_name=REGION)
    keep = set()
    for path in sorted(out.rglob("*")):
        if path.is_dir():
            continue
        key = path.relative_to(out).as_posix()
        keep.add(key)
        kind = mimetypes.guess_type(key)[0] or "application/octet-stream"
        if key.endswith(".webmanifest"):
            kind = "application/manifest+json"
        # Build files have content hashes in their names; everything else must
        # be checked again, so a new version (and sw.js) shows up.
        cache = (
            "public, max-age=31536000, immutable"
            if key.startswith("_next/static/")
            else "no-cache"
        )
        keys = [key]
        # /setup must find setup.html: S3 has no "try .html", so store it twice.
        if key.endswith(".html") and key not in ("index.html", "404.html"):
            keys.append(key.removesuffix(".html"))
        for name in keys:
            keep.add(name)
            s3.put_object(
                Bucket=bucket,
                Key=name,
                Body=path.read_bytes(),
                ContentType=kind,
                CacheControl=cache,
            )
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            if obj["Key"] not in keep:
                s3.delete_object(Bucket=bucket, Key=obj["Key"])
    print(f"app uploaded: {len(keep)} files")


def refresh(distribution: str) -> None:
    boto3.client("cloudfront").create_invalidation(
        DistributionId=distribution,
        InvalidationBatch={
            "Paths": {"Quantity": 1, "Items": ["/*"]},
            "CallerReference": str(time.time()),
        },
    )


def delete() -> None:
    cfn = boto3.client("cloudformation", region_name=REGION)
    try:
        outputs = {
            o["OutputKey"]: o["OutputValue"]
            for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]
        }
        bucket = boto3.resource("s3", region_name=REGION).Bucket(
            outputs["AppBucketName"]
        )
        bucket.objects.all().delete()
    except cfn.exceptions.ClientError as err:
        print(f"stack {STACK}: {err.response['Error']['Message']}")
    print(f"deleting stack {STACK} (CloudFront takes a few minutes) ...")
    cfn.delete_stack(StackName=STACK)
    cfn.get_waiter("stack_delete_complete").wait(
        StackName=STACK, WaiterConfig={"Delay": 20, "MaxAttempts": 90}
    )
    ssm = boto3.client("ssm", region_name=REGION)
    ssm.delete_parameters(
        Names=[SSM_PREFIX + "livekit-api-secret", SSM_PREFIX + "vapid-private-key"]
    )
    print("removed; PAIRLINE_WEB_URL and PAIRLINE_RING_URL are still in .env")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete", action="store_true")
    args = parser.parse_args()
    if args.delete:
        delete()
        return

    env = ensure_keys(read_env())
    if not env.get("LIVEKIT_URL", "").startswith("wss://"):
        sys.exit("LIVEKIT_URL in .env must be a LiveKit Cloud wss:// address")
    put_secrets(env)

    code = build_bundle()
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=REGION)
    bucket = artifacts_bucket(s3, account)
    key = f"web/{hashlib.sha256(code).hexdigest()[:16]}.zip"
    s3.put_object(Bucket=bucket, Key=key, Body=code)
    print(f"Lambda bundle: {len(code) / 1e6:.1f} MB")

    outputs = deploy_stack(env, bucket, key)
    upload_app(build_app(), outputs["AppBucketName"])
    refresh(outputs["DistributionId"])
    write_env({"PAIRLINE_WEB_URL": outputs["Url"], "PAIRLINE_RING_URL": outputs["Url"]})
    print(f"app: {outputs['Url']}  (call key: PAIRLINE_CALL_KEY in .env)")
    print("written to .env: PAIRLINE_WEB_URL, PAIRLINE_RING_URL")


if __name__ == "__main__":
    main()
