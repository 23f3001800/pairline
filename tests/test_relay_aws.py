"""The AWS relay's Lambda handlers, offline: a fake store and a fake API Gateway.

The fake daemon answers each request posted to its connection by sending the
response parts back through ws_handler, as API Gateway would.
"""

import json

import pytest
from botocore.exceptions import ClientError

from pairline.relay_protocol import Assembler, split, token_hash
from relay_aws import handler

DAEMON_TOKEN, CLIENT_TOKEN = "daemon-t", "client-t"


class FakeStore:
    def __init__(self) -> None:
        self.daemon = None
        self.part_items: dict[str, dict[int, dict]] = {}

    def get_daemon(self):
        return dict(self.daemon) if self.daemon else None

    def set_daemon(self, connection_id):
        self.daemon = {"connection_id": connection_id, "last_seen": handler.now()}

    def touch(self, connection_id):
        if not self.daemon or self.daemon["connection_id"] != connection_id:
            return False
        self.daemon["last_seen"] = handler.now()
        return True

    def drop_daemon(self, connection_id):
        if self.daemon and self.daemon["connection_id"] == connection_id:
            self.daemon = None

    def put_part(self, message):
        self.part_items.setdefault(message["id"], {})[int(message["part"])] = {
            "sk": int(message["part"]),
            "parts": int(message["parts"]),
            "data": message["data"],
        }

    def parts(self, message_id):
        return [v for _, v in sorted(self.part_items.get(message_id, {}).items())]


class FakeSockets:
    """API Gateway's management API. Answers requests like a daemon would."""

    def __init__(self, answer=None) -> None:
        self.posted: list[tuple[str, dict]] = []
        self.deleted: list[str] = []
        self.gone: set[str] = set()
        self.answer = answer
        self.assembler = Assembler()

    def post_to_connection(self, ConnectionId, Data):
        if ConnectionId in self.gone:
            raise ClientError({"Error": {"Code": "GoneException"}}, "PostToConnection")
        message = json.loads(Data)
        self.posted.append((ConnectionId, message))
        if message.get("type") == "request" and self.answer:
            request = self.assembler.add(message)
            if request is not None:
                reply = self.answer(request)
                for text in split("response", message["id"], reply):
                    handler.ws_handler(ws_event("$default", ConnectionId, body=text))

    def delete_connection(self, ConnectionId):
        self.deleted.append(ConnectionId)


def ws_event(route, connection_id, token=None, body=None):
    event = {"requestContext": {"routeKey": route, "connectionId": connection_id}}
    if token:
        event["headers"] = {"Authorization": f"Bearer {token}"}
    if body is not None:
        event["body"] = body
    return event


def http_event(method, path, token=CLIENT_TOKEN, body=None):
    event = {
        "requestContext": {"http": {"method": method}},
        "rawPath": path,
        "headers": {"authorization": f"Bearer {token}"} if token else {},
    }
    if body is not None:
        event["body"] = json.dumps(body)
    return event


def echo(request):
    return {"status": 200, "body": {"you_sent": request}}


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("DAEMON_TOKEN_SHA256", token_hash(DAEMON_TOKEN))
    monkeypatch.setenv("CLIENT_TOKEN_SHA256", token_hash(CLIENT_TOKEN))
    store, sockets = FakeStore(), FakeSockets(echo)
    monkeypatch.setattr(handler, "_store", store)
    monkeypatch.setattr(handler, "_sockets", sockets)
    return store, sockets


def no_sleep(_):
    pass


def connect(cid="c1"):
    return handler.ws_handler(ws_event("$connect", cid, DAEMON_TOKEN))


def test_daemon_connects_with_its_token(aws):
    store, _ = aws
    assert connect()["statusCode"] == 200
    assert store.daemon["connection_id"] == "c1"


def test_daemon_with_a_bad_token_is_refused(aws):
    store, _ = aws
    assert handler.ws_handler(ws_event("$connect", "c1", "nope"))["statusCode"] == 401
    assert handler.ws_handler(ws_event("$connect", "c2"))["statusCode"] == 401
    assert store.daemon is None


def test_ping_gets_a_pong_and_refreshes_last_seen(aws, monkeypatch):
    store, _ = aws
    connect()
    monkeypatch.setattr(handler, "now", lambda: 10_000.0)
    reply = handler.ws_handler(ws_event("$default", "c1", body='{"type":"ping"}'))
    assert json.loads(reply["body"]) == {"type": "pong"}
    assert store.daemon["last_seen"] == 10_000.0


def test_a_new_daemon_replaces_the_old_one_and_tells_it(aws):
    store, sockets = aws
    connect("old")
    connect("new")
    assert store.daemon["connection_id"] == "new"
    assert ("old", {"type": "replaced"}) in sockets.posted
    assert sockets.deleted == ["old"]
    # the old one's late ping is told again, and does not take over
    reply = handler.ws_handler(ws_event("$default", "old", body='{"type":"ping"}'))
    assert json.loads(reply["body"]) == {"type": "replaced"}
    handler.ws_handler(ws_event("$disconnect", "old"))
    assert store.daemon["connection_id"] == "new"


def test_call_goes_down_the_socket_and_the_reply_comes_back(aws):
    connect()
    reply = handler.http_handler(http_event("GET", "/sessions"), sleep=no_sleep)
    assert reply["statusCode"] == 200
    assert json.loads(reply["body"])["you_sent"] == {
        "method": "GET",
        "path": "/sessions",
        "body": None,
    }


def test_a_big_request_and_reply_travel_in_parts(aws):
    _, sockets = aws
    connect()
    frame = {"jpeg_b64": "A" * 300_000}
    reply = handler.http_handler(
        http_event(
            "POST", "/steering", body={"utterance": "like this", "frame": frame}
        ),
        sleep=no_sleep,
    )
    assert reply["statusCode"] == 200
    assert json.loads(reply["body"])["you_sent"]["body"]["frame"] == frame
    parts = [m for _, m in sockets.posted if m.get("type") == "request"]
    assert len(parts) > 10 and all(len(json.dumps(m)) < 32_000 for m in parts)


def test_bad_client_token(aws):
    connect()
    for token in ("wrong", None):
        reply = handler.http_handler(http_event("GET", "/sessions", token=token))
        assert reply["statusCode"] == 401


def test_off_the_allowlist_is_never_sent(aws):
    _, sockets = aws
    connect()
    for method, path in [
        ("POST", "/questions/q/answer"),
        ("POST", "/sessions/s/instructions"),
    ]:
        reply = handler.http_handler(http_event(method, path, body={}))
        assert reply["statusCode"] == 404
    assert not [m for _, m in sockets.posted if m.get("type") == "request"]


def test_no_daemon_or_a_silent_one_is_offline(aws, monkeypatch):
    store, _ = aws
    assert handler.http_handler(http_event("GET", "/sessions"))["statusCode"] == 503
    connect()
    store.daemon["last_seen"] -= 46  # no ping for longer than DEAD_AFTER_S
    reply = handler.http_handler(http_event("GET", "/sessions"))
    assert reply["statusCode"] == 503
    status = handler.http_handler(http_event("GET", "/relay/status"))
    assert json.loads(status["body"]) == {"daemon_connected": False}


def test_a_gone_connection_is_offline(aws):
    _, sockets = aws
    connect()
    sockets.gone.add("c1")
    assert handler.http_handler(http_event("GET", "/sessions"))["statusCode"] == 503


def test_no_answer_in_time_is_504(aws, monkeypatch):
    _, sockets = aws
    sockets.answer = None  # the daemon never replies
    connect()
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(handler, "now", lambda: float(next(clock)))
    store = handler._store
    store.daemon["last_seen"] = 0.0
    assert (
        handler.http_handler(http_event("GET", "/sessions"), sleep=no_sleep)[
            "statusCode"
        ]
        == 504
    )


def test_malformed_parts_are_rejected(aws):
    connect()
    for body in [
        '{"type":"response","id":"x","part":9,"parts":2,"data":""}',
        "not json",
        '{"type":"other"}',
    ]:
        assert (
            handler.ws_handler(ws_event("$default", "c1", body=body))["statusCode"]
            == 400
        )
