"""Local stdio MCP server that forwards to the AgentCore Gateway, signed with SigV4.

Coding agents speak MCP over stdio; the Gateway wants MCP over https with
AWS IAM (SigV4). This proxy sits between them. It signs as the
"pairline-agent-gateway" role, which may only invoke this Gateway, so the
agent never gets your full AWS login and never sees a GitHub token.

Add it to an agent (any MCP client), e.g. Claude Code:
  claude mcp add pairline-release -- uv run --project /path/to/pairline \\
      python -m pairline.gateway_proxy

Environment (written to .env by scripts/deploy_gateway.py):
  PAIRLINE_GATEWAY_URL      https://<id>.gateway.bedrock-agentcore.<region>.amazonaws.com/mcp
  PAIRLINE_AGENT_ROLE_ARN   the invoke-only role to assume
  AWS_PROFILE               the profile allowed to assume it
"""

import json
import logging
import os
import sys

import anyio
import boto3
import httpx2
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

logging.basicConfig(stream=sys.stderr, level=logging.INFO)
logger = logging.getLogger("pairline.gateway_proxy")
SERVICE = "bedrock-agentcore"


def agent_credentials(role_arn: str | None, region: str):
    """Short-lived credentials for the invoke-only role (or the profile's own)."""
    session = boto3.Session(region_name=region)
    if not role_arn:
        return session.get_credentials().get_frozen_credentials()
    got = session.client("sts").assume_role(
        RoleArn=role_arn, RoleSessionName="pairline-agent", DurationSeconds=3600
    )["Credentials"]
    return (
        boto3.Session(
            aws_access_key_id=got["AccessKeyId"],
            aws_secret_access_key=got["SecretAccessKey"],
            aws_session_token=got["SessionToken"],
            region_name=region,
        )
        .get_credentials()
        .get_frozen_credentials()
    )


class SigV4(httpx2.Auth):
    requires_request_body = True

    def __init__(self, credentials, region: str) -> None:
        self.credentials, self.region = credentials, region

    def auth_flow(self, request):
        signed = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers={k: v for k, v in request.headers.items()
                     if k.lower() not in ("connection", "accept-encoding")},
        )  # fmt: skip
        SigV4Auth(self.credentials, SERVICE, self.region).add_auth(signed)
        for key, value in signed.headers.items():
            request.headers[key] = value
        yield request


def region_of(url: str) -> str:
    host = url.split("//", 1)[1].split("/", 1)[0]
    return host.split(".")[-3]  # <id>.gateway.bedrock-agentcore.<region>.amazonaws.com


async def serve(url: str, role_arn: str | None) -> None:
    region = region_of(url)
    auth = SigV4(agent_credentials(role_arn, region), region)
    async with (
        httpx2.AsyncClient(auth=auth, timeout=60) as http,
        streamable_http_client(url, http_client=http) as (read, write),
        ClientSession(read, write) as upstream,
    ):
        await upstream.initialize()

        async def list_tools(ctx, params):
            return await upstream.list_tools(params=params)

        async def call_tool(ctx, params):
            return await upstream.call_tool(params.name, params.arguments)

        server = Server(
            "pairline-release",
            instructions="Merge, release and deploy through the AgentCore Gateway.",
            on_list_tools=list_tools,
            on_call_tool=call_tool,
        )
        async with stdio_server() as (r, w):
            await server.run(r, w, server.create_initialization_options())


def main() -> None:
    url = os.environ.get("PAIRLINE_GATEWAY_URL")
    if not url:
        sys.exit("PAIRLINE_GATEWAY_URL is not set: run scripts/deploy_gateway.py")
    anyio.run(serve, url, os.environ.get("PAIRLINE_AGENT_ROLE_ARN"))


async def call_once(name: str, arguments: dict) -> str:
    """For scripts and checks: one tool call through the Gateway."""
    url = os.environ["PAIRLINE_GATEWAY_URL"]
    region = region_of(url)
    auth = SigV4(
        agent_credentials(os.environ.get("PAIRLINE_AGENT_ROLE_ARN"), region), region
    )
    async with (
        httpx2.AsyncClient(auth=auth, timeout=60) as http,
        streamable_http_client(url, http_client=http) as (read, write),
        ClientSession(read, write) as upstream,
    ):
        await upstream.initialize()
        if name == "list":
            tools = await upstream.list_tools()
            return json.dumps([t.name for t in tools.tools])
        result = await upstream.call_tool(name, arguments)
        return " ".join(getattr(c, "text", "") for c in result.content)


if __name__ == "__main__":
    main()
