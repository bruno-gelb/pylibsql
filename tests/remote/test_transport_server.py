"""The HTTP transport against a real libsql-server, and against servers that are down or never answer."""

import socket
import sqlite3
import time
from collections.abc import Iterator

import pytest

from pylibsql import _errors as errors
from pylibsql import _hrana as hrana
from pylibsql._transport import HttpTransport


def execute(sql: str) -> hrana.Json:
    return hrana.execute_request(hrana.stmt(sql))


def ok(result: hrana.StreamResult) -> hrana.Json:
    assert not isinstance(result, hrana.Error), result
    return result


def test_a_transaction_spans_requests_through_the_baton(server_url: str) -> None:
    t = HttpTransport()
    first = t.pipeline(server_url, None, [execute("CREATE TABLE t (x)"), execute("BEGIN IMMEDIATE")])
    assert first.baton
    second = t.pipeline(server_url, first.baton, [execute("INSERT INTO t VALUES (1)"), hrana.get_autocommit_request()])
    assert ok(second.results[1])["is_autocommit"] is False

    # another stream does not see the uncommitted row
    other = t.pipeline(server_url, None, [execute("SELECT count(*) FROM t"), hrana.close_request()])
    assert hrana.StmtResult.decode(ok(other.results[0])["result"]).rows == [(0,)]

    third = t.pipeline(server_url, second.baton, [execute("COMMIT"), hrana.close_request()])
    ok(third.results[0])
    assert third.baton is None  # closed

    after = t.pipeline(server_url, None, [execute("SELECT count(*) FROM t"), hrana.close_request()])
    assert hrana.StmtResult.decode(ok(after.results[0])["result"]).rows == [(1,)]


def test_a_reused_baton_is_refused(server_url: str) -> None:
    t = HttpTransport()
    first = t.pipeline(server_url, None, [execute("SELECT 1")])
    t.pipeline(server_url, first.baton, [execute("SELECT 1")])
    with pytest.raises(sqlite3.OperationalError, match="HTTP 400"):
        t.pipeline(server_url, first.baton, [execute("SELECT 1")])


def test_statement_errors_are_results_not_exceptions(server_url: str) -> None:
    response = HttpTransport().pipeline(server_url, None, [execute("SELEC 1"), hrana.close_request()])
    error = response.results[0]
    assert isinstance(error, hrana.Error) and error.code == "SQL_PARSE_ERROR"


def test_a_closed_port_fails_fast() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    started = time.monotonic()
    with pytest.raises(errors.ConnectionLostError, match="could not connect"):
        HttpTransport(timeout=2.0).pipeline(f"http://127.0.0.1:{port}", None, [execute("SELECT 1")])
    assert time.monotonic() - started < 2.0


@pytest.fixture
def black_hole() -> Iterator[str]:
    """A server that accepts connections (the kernel's backlog does) and never answers."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"


def test_a_server_that_never_answers_times_out(black_hole: str) -> None:
    started = time.monotonic()
    with pytest.raises(errors.ConnectionLostError, match="no answer .* in time"):
        HttpTransport(timeout=0.5).pipeline(black_hole, None, [execute("SELECT 1")])
    assert time.monotonic() - started < 3.0
