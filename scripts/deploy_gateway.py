"""Deploy (or remove) the release tools behind AgentCore Gateway.

    set -a; . ./.env; set +a
    uv run python scripts/deploy_gateway.py           # deploy or update
    uv run python scripts/deploy_gateway.py --delete  # remove it all

All in ap-southeast-2:
  1. builds release_tools/ for arm64 / Python 3.13 and uploads it to the
     private artifacts bucket
  2. IAM role for the runtime: logs, plus reading only the GitHub App key
     from AgentCore Identity (its workload token, that one credential
     provider, and its secret)
  3. AgentCore Runtime "pairline_release_tools": an MCP server (stateless
     streamable HTTP), IAM-authorised; only the Gateway's role may invoke it
  4. AgentCore Gateway "pairline-release" (MCP, AWS_IAM inbound) with the
     runtime as its MCP server target; the Gateway signs its calls with its
     own role (GATEWAY_IAM_ROLE)
  5. IAM role "pairline-agent-gateway" that can only invoke this Gateway:
     agents use it (through mcp-proxy-for-aws), not your full-access login
  6. writes PAIRLINE_GATEWAY_URL and the role ARN to .env

Needs scripts/github_setup.py app first (the key must be in Identity).
"""

import argparse
import hashlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zipfile

import boto3

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from deploy_relay import REGION, artifacts_bucket, read_env, write_env
from deploy_web import pinned

WORKLOAD = "pairline-release-tools"
RUNTIME = "pairline_release_tools"
GATEWAY = "pairline-release"
TARGET = "github-release"
RUNTIME_ROLE = "pairline-release-runtime"
GATEWAY_ROLE = "pairline-release-gateway"
AGENT_ROLE = "pairline-agent-gateway"
BUNDLE = ["mcp", "httpx", "pyjwt", "cryptography", "uvicorn", "boto3"]
CODE = ["release_tools/__init__.py", "release_tools/server.py"]


def build_bundle() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--target", tmp,
             "--python-platform", "aarch64-manylinux2014", "--python-version", "3.13",
             "--only-binary", ":all:", *[pinned(s) for s in BUNDLE]],
            check=True,
        )  # fmt: skip
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            files = [(p, p.relative_to(tmp).as_posix())
                     for p in sorted(pathlib.Path(tmp).rglob("*"))]  # fmt: skip
            files += [(ROOT / name, name) for name in CODE]
            for path, name in files:
                if path.is_dir() or "__pycache__" in name:
                    continue
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.external_attr = (
                    0o755 << 16 if name.startswith("bin/") else 0o644 << 16
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, path.read_bytes())
        return out.getvalue()


def trust(service: str, account: str) -> str:
    return json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": service},
            "Action": "sts:AssumeRole",
            "Condition": {
                "StringEquals": {"aws:SourceAccount": account},
                "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{REGION}:{account}:*"},
            },
        }],
    })  # fmt: skip


def put_role(iam, name: str, trust_doc: str, policy: dict, about: str) -> str:
    try:
        arn = iam.create_role(
            RoleName=name, AssumeRolePolicyDocument=trust_doc, Description=about
        )["Role"]["Arn"]
        print(f"created IAM role {name}")
        time.sleep(10)  # new roles take a moment to be usable
    except iam.exceptions.EntityAlreadyExistsException:
        iam.update_assume_role_policy(RoleName=name, PolicyDocument=trust_doc)
        arn = iam.get_role(RoleName=name)["Role"]["Arn"]
    iam.put_role_policy(
        RoleName=name, PolicyName="pairline", PolicyDocument=json.dumps(policy)
    )
    return arn


def runtime_policy(account: str, provider: str) -> dict:
    base = f"arn:aws:bedrock-agentcore:{REGION}:{account}"
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow",
             "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
                        "logs:DescribeLogStreams", "logs:DescribeLogGroups"],
             "Resource": f"arn:aws:logs:{REGION}:{account}:log-group:/aws/bedrock-agentcore/*"},
            {"Effect": "Allow", "Action": ["bedrock-agentcore:GetWorkloadAccessToken"],
             "Resource": [f"{base}:workload-identity-directory/default",
                          f"{base}:workload-identity-directory/default/workload-identity/*"]},
            {"Effect": "Allow", "Action": ["bedrock-agentcore:GetResourceApiKey"],
             "Resource": [f"{base}:token-vault/default",
                          f"{base}:token-vault/default/apikeycredentialprovider/{provider}",
                          f"{base}:workload-identity-directory/default",
                          f"{base}:workload-identity-directory/default/workload-identity/*"]},
            {"Effect": "Allow", "Action": ["secretsmanager:GetSecretValue"],
             "Resource": f"arn:aws:secretsmanager:{REGION}:{account}:secret:"
                         f"bedrock-agentcore-identity!default/apikey/{provider}*"},
        ],
    }  # fmt: skip


def wait(get, ready=("READY",), what="resource") -> dict:
    for _ in range(120):
        item = get()
        status = item.get("status")
        if status in ready:
            return item
        if status and "FAILED" in status:
            raise SystemExit(
                f"{what} failed: {item.get('statusReasons') or item.get('failureReason')}"
            )
        time.sleep(5)
    raise SystemExit(f"{what} not ready after 10 minutes")


def find(items: list[dict], key: str, name: str) -> dict | None:
    return next((i for i in items if i.get(key) == name), None)


def deploy() -> None:
    env = read_env()
    for need in ("PAIRLINE_GITHUB_APP_ID", "PAIRLINE_GITHUB_REPO"):
        if not env.get(need):
            raise SystemExit(f"{need} missing: run scripts/github_setup.py app first")
    provider = env.get("PAIRLINE_KEY_PROVIDER", "pairline-github-app")
    account = boto3.client("sts").get_caller_identity()["Account"]
    iam, s3 = boto3.client("iam"), boto3.client("s3", region_name=REGION)
    control = boto3.client("bedrock-agentcore-control", region_name=REGION)
    control.get_api_key_credential_provider(name=provider)  # the key is there

    code = build_bundle()
    bucket = artifacts_bucket(s3, account)
    key = f"gateway/{hashlib.sha256(code).hexdigest()[:16]}.zip"
    s3.put_object(Bucket=bucket, Key=key, Body=code)
    print(f"runtime bundle: {len(code) / 1e6:.1f} MB")

    runtime_role = put_role(
        iam, RUNTIME_ROLE, trust("bedrock-agentcore.amazonaws.com", account),
        runtime_policy(account, provider), "Pairline release tools on AgentCore Runtime",
    )  # fmt: skip
    artifact = {"codeConfiguration": {
        "code": {"s3": {"bucket": bucket, "prefix": key}},
        "runtime": "PYTHON_3_13",
        "entryPoint": ["release_tools/server.py"],
    }}  # fmt: skip
    common = {
        "agentRuntimeArtifact": artifact,
        "roleArn": runtime_role,
        "networkConfiguration": {"networkMode": "PUBLIC"},
        "protocolConfiguration": {"serverProtocol": "MCP"},
    }
    variables = {
        "PAIRLINE_GITHUB_APP_ID": env["PAIRLINE_GITHUB_APP_ID"],
        "PAIRLINE_ALLOWED_REPOS": env["PAIRLINE_GITHUB_REPO"],
        "PAIRLINE_KEY_PROVIDER": provider,
        "PYTHONPATH": ".",
    }
    found = find(
        control.list_agent_runtimes()["agentRuntimes"], "agentRuntimeName", RUNTIME
    )
    if found is None:
        made = control.create_agent_runtime(
            agentRuntimeName=RUNTIME, environmentVariables=variables, **common
        )
        runtime_id = made["agentRuntimeId"]
        print(f"created AgentCore Runtime {RUNTIME}")
    else:
        runtime_id = found["agentRuntimeId"]
    get_runtime = lambda: control.get_agent_runtime(agentRuntimeId=runtime_id)
    runtime = wait(get_runtime, what="runtime")
    # The runtime's own identity is service-linked: code in it can't get a
    # token for it. So the tools use a standalone workload identity of ours.
    try:
        control.create_workload_identity(name=WORKLOAD)
        print(f"created workload identity {WORKLOAD}")
    except (control.exceptions.ConflictException,
            control.exceptions.ValidationException) as err:  # fmt: skip
        if "exist" not in str(err).lower():
            raise
    workload = WORKLOAD
    control.update_agent_runtime(
        agentRuntimeId=runtime_id,
        environmentVariables={**variables, "PAIRLINE_WORKLOAD_NAME": workload},
        **common,
    )
    time.sleep(5)
    runtime = wait(get_runtime, what="runtime")
    runtime_arn = runtime["agentRuntimeArn"]
    endpoint = (
        f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/"
        f"{urllib.parse.quote(runtime_arn, safe='')}/invocations?qualifier=DEFAULT"
    )

    gateway_role = put_role(
        iam, GATEWAY_ROLE, trust("bedrock-agentcore.amazonaws.com", account),
        {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": ["bedrock-agentcore:InvokeAgentRuntime"],
            "Resource": [runtime_arn, f"{runtime_arn}/*"]}]},
        "Pairline release gateway: may invoke only the release tools runtime",
    )  # fmt: skip
    found = find(control.list_gateways()["items"], "name", GATEWAY)
    if found is None:
        gateway_id = control.create_gateway(
            name=GATEWAY,
            description="Merge, release and deploy for Pairline agents",
            roleArn=gateway_role,
            protocolType="MCP",
            authorizerType="AWS_IAM",
        )["gatewayId"]
        print(f"created AgentCore Gateway {GATEWAY}")
    else:
        gateway_id = found["gatewayId"]
    gateway = wait(
        lambda: control.get_gateway(gatewayIdentifier=gateway_id), what="gateway"
    )

    target = {"mcp": {"mcpServer": {"endpoint": endpoint}}}
    creds = [{"credentialProviderType": "GATEWAY_IAM_ROLE",
              "credentialProvider": {"iamCredentialProvider": {
                  "service": "bedrock-agentcore", "region": REGION}}}]  # fmt: skip
    targets = control.list_gateway_targets(gatewayIdentifier=gateway_id)["items"]
    found = find(targets, "name", TARGET)
    if found is None:
        target_id = control.create_gateway_target(
            gatewayIdentifier=gateway_id, name=TARGET,
            targetConfiguration=target, credentialProviderConfigurations=creds,
        )["targetId"]  # fmt: skip
        print(f"added Gateway target {TARGET}")
    else:
        target_id = found["targetId"]
        control.update_gateway_target(
            gatewayIdentifier=gateway_id, targetId=target_id, name=TARGET,
            targetConfiguration=target, credentialProviderConfigurations=creds,
        )  # fmt: skip
    wait(lambda: control.get_gateway_target(gatewayIdentifier=gateway_id, targetId=target_id),
         what="gateway target")  # fmt: skip

    me = boto3.client("sts").get_caller_identity()["Arn"]
    caller_role = (
        me.split(":assumed-role/")[1].split("/")[0] if ":assumed-role/" in me else None
    )
    # The real ARN: roles can sit under a path (/aws-reserved/...).
    principal = (iam.get_role(RoleName=caller_role)["Role"]["Arn"] if caller_role
                 else f"arn:aws:iam::{account}:root")  # fmt: skip
    agent_role = put_role(
        iam, AGENT_ROLE,
        json.dumps({"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"AWS": principal}, "Action": "sts:AssumeRole"}]}),
        {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": ["bedrock-agentcore:InvokeGateway"],
            "Resource": gateway["gatewayArn"]}]},
        "Coding agents: may only call the Pairline release gateway",
    )  # fmt: skip
    write_env({
        "PAIRLINE_GATEWAY_URL": gateway["gatewayUrl"],
        "PAIRLINE_AGENT_ROLE_ARN": agent_role,
    })  # fmt: skip
    print(f"Gateway URL: {gateway['gatewayUrl']}")
    print("Saved PAIRLINE_GATEWAY_URL and PAIRLINE_AGENT_ROLE_ARN to .env.")


def delete() -> None:
    control = boto3.client("bedrock-agentcore-control", region_name=REGION)
    iam = boto3.client("iam")
    gateway = find(control.list_gateways()["items"], "name", GATEWAY)
    if gateway:
        gid = gateway["gatewayId"]
        for t in control.list_gateway_targets(gatewayIdentifier=gid)["items"]:
            control.delete_gateway_target(gatewayIdentifier=gid, targetId=t["targetId"])
        for _ in range(60):
            if not control.list_gateway_targets(gatewayIdentifier=gid)["items"]:
                break
            time.sleep(3)
        control.delete_gateway(gatewayIdentifier=gid)
        print(f"deleted gateway {GATEWAY}")
    runtime = find(
        control.list_agent_runtimes()["agentRuntimes"], "agentRuntimeName", RUNTIME
    )
    if runtime:
        control.delete_agent_runtime(agentRuntimeId=runtime["agentRuntimeId"])
        print(f"deleted runtime {RUNTIME}")
    try:
        control.delete_workload_identity(name=WORKLOAD)
        print(f"deleted workload identity {WORKLOAD}")
    except control.exceptions.ResourceNotFoundException:
        pass
    for role in (RUNTIME_ROLE, GATEWAY_ROLE, AGENT_ROLE):
        try:
            iam.delete_role_policy(RoleName=role, PolicyName="pairline")
            iam.delete_role(RoleName=role)
            print(f"deleted IAM role {role}")
        except iam.exceptions.NoSuchEntityException:
            pass
    print("The GitHub App key stays in AgentCore Identity; delete it with "
          "aws bedrock-agentcore-control delete-api-key-credential-provider.")  # fmt: skip


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete", action="store_true")
    delete() if parser.parse_args().delete else deploy()
