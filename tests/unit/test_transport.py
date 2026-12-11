"""The HTTP transport against a fake server (httpx.MockTransport): requests, responses and every way they fail."""

import json
import sqlite3
from collections.abc import Callable

import httpx
import pytest

import pylibsql
from pylibsql import _errors as errors
from pylibsql import _hrana as hrana
from pylibsql import _transport as transport

URL = "https://db.example.com"

OK_BODY = {
    "baton": "b2",
    "base_url": None,
    "results": [{"type": "ok", "response": {"type": "get_autocommit", "is_autocommit": True}}],
}


def make(handler: Callable[[httpx.Request], httpx.Response], **kwargs: object) -> transport.HttpTransport:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return transport.HttpTransport(client=client, **kwargs)  # ty: ignore[invalid-argument-type]


def test_posts_the_pipeline() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=OK_BODY)

    response = make(handler, auth_token="tok").pipeline(URL, "b1", [hrana.get_autocommit_request()])

    assert response == hrana.PipelineResponse("b2", None, [{"type": "get_autocommit", "is_autocommit": True}])
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == f"{URL}/v3/pipeline"
    assert request.headers["authorization"] == "Bearer tok"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["user-agent"] == f"pylibsql/{pylibsql.__version__}"
    assert json.loads(request.content) == {"baton": "b1", "requests": [{"type": "get_autocommit"}]}


def test_no_token_no_authorization_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=OK_BODY)

    make(handler).pipeline(URL, None, [])
    assert "authorization" not in seen[0].headers


def test_refuses_to_send_nan() -> None:
    t = make(lambda request: httpx.Response(200, json=OK_BODY))
    with pytest.raises(ValueError, match="JSON"):
        t.pipeline(URL, None, [{"type": "execute", "stmt": {"sql": "SELECT ?", "args": [{"value": float("nan")}]}}])


def test_stream_expired() -> None:
    body = {"message": "The stream has expired due to inactivity", "code": "STREAM_EXPIRED"}
    t = make(lambda request: httpx.Response(400, json=body))
    with pytest.raises(errors.StreamExpiredError, match="expired") as caught:
        t.pipeline(URL, "old", [])
    assert isinstance(caught.value, sqlite3.OperationalError)
    assert caught.value.hrana_code == "STREAM_EXPIRED"  # ty: ignore[missing-attribute]
    assert caught.value.http_status == 400  # ty: ignore[missing-attribute]


def test_protocol_error_in_plain_text() -> None:
    t = make(lambda request: httpx.Response(400, text="Baton has been reused", headers={"content-type": "text/plain"}))
    with pytest.raises(sqlite3.OperationalError, match=r"HTTP 400 from https://db.example.com: Baton has been reused"):
        t.pipeline(URL, "old", [])


@pytest.mark.parametrize("status", [401, 403])
def test_authentication_failed(status: int) -> None:
    t = make(lambda request: httpx.Response(status, text="Unauthorized"))
    with pytest.raises(sqlite3.OperationalError, match=f"authentication failed .* \\(HTTP {status}\\): Unauthorized"):
        t.pipeline(URL, None, [])


def test_not_a_hrana_server() -> None:
    t = make(lambda request: httpx.Response(404, text="<html>Not Found</html>"))
    with pytest.raises(sqlite3.OperationalError, match="does not speak Hrana 3"):
        t.pipeline(URL, None, [])


def test_long_html_error_is_cut() -> None:
    t = make(lambda request: httpx.Response(502, html="<html>" + "x" * 5000 + "</html>"))
    with pytest.raises(sqlite3.OperationalError, match="HTTP 502") as caught:
        t.pipeline(URL, None, [])
    assert len(str(caught.value)) < 600


def test_garbage_on_200() -> None:
    t = make(lambda request: httpx.Response(200, text="not json"))
    with pytest.raises(sqlite3.InterfaceError, match="unexpected response"):
        t.pipeline(URL, None, [])


def test_connect_error_is_retried_once() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json=OK_BODY)

    assert make(handler).pipeline(URL, None, []).baton == "b2"
    assert len(calls) == 2


def test_connect_error_twice_is_connection_lost() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(errors.ConnectionLostError, match="could not connect to https://db.example.com"):
        make(handler).pipeline(URL, None, [])
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (httpx.ReadTimeout, "no answer from https://db.example.com in time"),
        (httpx.WriteTimeout, "no answer from https://db.example.com in time"),
        (httpx.RemoteProtocolError, "the connection to https://db.example.com broke"),
        (httpx.ReadError, "the connection to https://db.example.com broke"),
    ],
)
def test_failure_after_sending_is_never_retried(exception: type[httpx.TransportError], message: str) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise exception("boom", request=request)

    with pytest.raises(errors.ConnectionLostError, match=message) as caught:
        make(handler).pipeline(URL, "b1", [])
    assert "may or may not have run" in str(caught.value)
    assert isinstance(caught.value, sqlite3.OperationalError)
    assert len(calls) == 1


def test_timeout_is_passed_per_request() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, json=OK_BODY)

    make(handler).pipeline(URL, None, [])
    make(handler, timeout=1.5).pipeline(URL, None, [])
    assert seen[0] == transport.DEFAULT_TIMEOUT.as_dict()
    assert seen[1] == httpx.Timeout(1.5).as_dict()


def test_shared_client_is_one_per_process() -> None:
    assert transport.shared_client() is transport.shared_client()


def test_shared_client_is_dropped_in_a_forked_child() -> None:
    before = transport.shared_client()
    transport._forget_shared_client()
    after = transport.shared_client()
    assert after is not before
