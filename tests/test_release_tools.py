"""Merge, release and deploy tools that run on AgentCore Runtime."""

import base64
import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from release_tools.server import GitHub, ToolRefused, build_server, decode_key

REPO = "octo/demo"


@pytest.fixture(scope="module")
def key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


class FakeGitHub:
    def __init__(self, key_pem: str, head_ref="agent/fix-login", state="open"):
        self.public = serialization.load_pem_private_key(
            key_pem.encode(), None
        ).public_key()
        self.head_ref, self.state = head_ref, state
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.calls.append((request.method, path, body))
        auth = request.headers["authorization"].removeprefix("Bearer ")
        if path.startswith("/app") or path.endswith("/installation"):
            claims = jwt.decode(auth, self.public, algorithms=["RS256"])
            assert claims["iss"] == "123"
            if path.endswith("/installation"):
                return httpx.Response(200, json={"id": 77})
            assert body["repositories"] == ["demo"]
            return httpx.Response(201, json={"token": "ghs_installation"})
        assert auth == "ghs_installation"
        if request.method == "GET" and path == f"/repos/{REPO}/pulls/5":
            return httpx.Response(200, json={
                "state": self.state,
                "head": {"ref": self.head_ref, "sha": "a" * 40,
                         "repo": {"full_name": REPO}},
                "base": {"ref": "main", "repo": {"default_branch": "main"}},
            })  # fmt: skip
        if request.method == "PUT" and path == f"/repos/{REPO}/pulls/5/merge":
            return httpx.Response(200, json={"sha": "b" * 40, "merged": True})
        if path == f"/repos/{REPO}/releases":
            return httpx.Response(201, json={"html_url": "https://github.com/x/r"})
        if path.endswith("/dispatches"):
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "Not Found"})


def github(key_pem, fake) -> GitHub:
    return GitHub("123", lambda: key_pem, {REPO}, transport=httpx.MockTransport(fake))


def test_merge_uses_a_short_lived_installation_token(key_pem):
    fake = FakeGitHub(key_pem)
    out = github(key_pem, fake).merge(REPO, 5, "squash", "a" * 40)
    assert out.startswith("Merged #5 into main (squash)")
    merge = next(c for c in fake.calls if c[0] == "PUT")
    assert merge[2] == {"merge_method": "squash", "sha": "a" * 40}


@pytest.mark.parametrize(
    ("kwargs", "args", "why"),
    [
        ({"head_ref": "feature/x"}, (REPO, 5, "squash", None), "only agent/*"),
        ({"state": "closed"}, (REPO, 5, "squash", None), "not open"),
        ({}, (REPO, 5, "squash", "c" * 40), "changed since it was reviewed"),
        ({}, ("someone/else", 5, "squash", None), "not a repository"),
    ],
)
def test_merge_refusals(key_pem, kwargs, args, why):
    fake = FakeGitHub(key_pem, **kwargs)
    with pytest.raises(ToolRefused, match=why):
        github(key_pem, fake).merge(*args)
    assert not [c for c in fake.calls if c[0] == "PUT"]


def test_release_and_deploy(key_pem):
    gh = github(key_pem, FakeGitHub(key_pem))
    assert gh.release(REPO, "v1.2.0", "", "notes", "main").startswith("Released v1.2.0")
    with pytest.raises(ToolRefused, match="version tag"):
        gh.release(REPO, "latest", "", "", "main")
    assert (
        gh.deploy(REPO, "deploy.yml", "main", {})
        == f"Started deploy.yml on main in {REPO}."
    )
    with pytest.raises(ToolRefused, match="workflow file"):
        gh.deploy(REPO, "../x", "main", {})


def test_the_key_is_stored_base64(key_pem):
    assert decode_key(base64.b64encode(key_pem.encode()).decode()) == key_pem
    assert decode_key(key_pem) == key_pem


async def test_tools_are_served_over_mcp(key_pem):
    server = build_server(github(key_pem, FakeGitHub(key_pem, head_ref="main")))
    tools = {t.name for t in await server.list_tools()}
    assert tools == {"merge_pull_request", "create_release", "deploy"}
    result = await server.call_tool("merge_pull_request", {"repo": REPO, "number": 5})
    text = json.dumps(result, default=str)
    assert "Refused" in text and "only agent/*" in text


async def test_a_failure_fetching_the_key_says_nothing_was_changed():
    def no_key() -> str:
        raise PermissionError("AccessDenied on GetResourceApiKey")

    server = build_server(GitHub("1", no_key, {REPO}, transport=httpx.MockTransport(
        lambda r: httpx.Response(500))))  # fmt: skip
    result = await server.call_tool("merge_pull_request", {"repo": REPO, "number": 5})
    text = json.dumps(result, default=str)
    assert "PermissionError" in text and "nothing was changed" in text
    assert "AccessDenied" not in text  # details go to the log, not the agent


@pytest.fixture
def anyio_backend():
    return "asyncio"


pytestmark = pytest.mark.anyio
