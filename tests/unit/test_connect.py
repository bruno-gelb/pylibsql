"""What `connect()` hands back for each kind of database argument, without a server."""

import sqlite3
from pathlib import Path

import httpx
import pytest

import pylibsql
from pylibsql._cursor import is_dml


@pytest.mark.parametrize("database", [":memory:", "file::memory:"])
def test_local_databases_are_plain_sqlite3(database: str) -> None:
    connection = pylibsql.connect(database, uri=database.startswith("file:"), autocommit=True)
    assert type(connection) is sqlite3.Connection
    assert connection.autocommit is True
    connection.close()


def test_a_path_is_plain_sqlite3(tmp_path: Path) -> None:
    connection = pylibsql.connect(tmp_path / "x.db", isolation_level=None, check_same_thread=False)
    assert type(connection) is sqlite3.Connection
    assert connection.isolation_level is None
    connection.close()


def test_a_local_factory_is_passed_through(tmp_path: Path) -> None:
    class Mine(sqlite3.Connection):
        pass

    connection = pylibsql.connect(tmp_path / "x.db", factory=Mine)
    assert type(connection) is Mine
    connection.close()


def test_server_options_are_refused_for_a_file() -> None:
    with pytest.raises(sqlite3.InterfaceError, match="only for a libSQL server URL"):
        pylibsql.connect(":memory:", auth_token="t")


def test_a_url_is_a_remote_connection_without_network_io() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("connect() must not talk to the server")

    client = httpx.Client(transport=httpx.MockTransport(refuse))
    connection = pylibsql.connect("libsql://db.example.com", auth_token="t", http_client=client, autocommit=True)
    assert isinstance(connection, pylibsql.Connection)
    assert connection.autocommit is True
    assert connection.isolation_level == "DEFERRED"
    connection.close()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"detect_types": sqlite3.PARSE_DECLTYPES}, "detect_types"), ({"factory": sqlite3.Connection}, "factory")],
)
def test_unsupported_remote_options(kwargs: dict, message: str) -> None:
    with pytest.raises(sqlite3.NotSupportedError, match=message):
        pylibsql.connect("libsql://db.example.com", **kwargs)


@pytest.mark.parametrize(
    ("sql", "dml"),
    [
        ("INSERT INTO t VALUES (1)", True),
        ("  insert into t values (1)", True),
        ("UPDATE t SET x = 1", True),
        ("DELETE FROM t", True),
        ("REPLACE INTO t VALUES (1)", True),
        ("-- comment\nINSERT INTO t VALUES (1)", True),
        ("/* a */ /* b */ DELETE FROM t", True),
        ("SELECT 1", False),
        ("WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a", False),
        ("CREATE TABLE t (x)", False),
        ("-- only a comment", False),
        ("/* unterminated", False),
        ("", False),
    ],
)
def test_is_dml(sql: str, dml: bool) -> None:
    assert is_dml(sql) is dml
