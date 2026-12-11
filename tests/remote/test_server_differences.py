"""Where libsql-server differs from a local SQLite file, as the README lists it.

These tests pin the server's behavior down: if a new server version changes it, they fail, and the README's list of
differences needs updating. Checked against libsql-server 0.24 (SQLite 3.47).
"""

import sqlite3
from collections.abc import Iterator

import pytest

import pylibsql
from pylibsql import AnyConnection


@pytest.fixture
def server(server_url: str) -> Iterator[AnyConnection]:
    connection = pylibsql.connect(server_url, autocommit=True)
    yield connection
    connection.close()


REFUSED = [
    # the server manages its own files, journal and connections
    "PRAGMA journal_mode = WAL",
    "PRAGMA journal_mode = DELETE",
    "PRAGMA busy_timeout = 1000",
    "PRAGMA wal_checkpoint",
    "PRAGMA wal_checkpoint(TRUNCATE)",
    "PRAGMA synchronous = OFF",
    "PRAGMA cache_size = 100",
    "PRAGMA temp_store = MEMORY",
    "PRAGMA optimize",
    "PRAGMA incremental_vacuum",
    "PRAGMA shrink_memory",
    "PRAGMA writable_schema",
    "VACUUM",
    "VACUUM INTO 'copy.db'",
    "ANALYZE",
    "ATTACH 'other.db' AS other",
    # connection settings other than foreign_keys, defer_foreign_keys and user_version
    "PRAGMA query_only = ON",
    "PRAGMA recursive_triggers = ON",
    "PRAGMA case_sensitive_like = ON",
    # temporary objects
    "CREATE TEMP TABLE t (x)",
    "CREATE TEMPORARY TABLE t (x)",
    "CREATE TEMP VIEW v AS SELECT 1",
]


@pytest.mark.parametrize("sql", REFUSED)
def test_refused_statements(server: AnyConnection, sql: str) -> None:
    with pytest.raises(sqlite3.OperationalError, match=r"^unsupported statement: "):
        server.execute(sql)


def test_connection_settings_that_work(server: AnyConnection) -> None:
    server.execute("PRAGMA foreign_keys = OFF")
    server.execute("PRAGMA defer_foreign_keys = ON")
    server.execute("PRAGMA user_version = 3")
    assert server.execute("PRAGMA user_version").fetchone() == (3,)


def test_storage_settings_read_as_the_server_set_them(server: AnyConnection) -> None:
    assert server.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    assert server.execute("PRAGMA synchronous").fetchone() == (1,)  # NORMAL
    assert server.execute("PRAGMA busy_timeout").fetchone() == (100,)  # the server waits for locks itself


def test_foreign_keys_are_on_by_default(server: AnyConnection) -> None:
    assert server.execute("PRAGMA foreign_keys").fetchone() == (1,)  # off by default in SQLite


def test_generate_series_is_built_in(server: AnyConnection) -> None:
    assert server.execute("SELECT value FROM generate_series(1, 3)").fetchall() == [(1,), (2,), (3,)]


def test_infinite_floats_are_refused(server: AnyConnection) -> None:
    with pytest.raises(sqlite3.DataError, match="infinite floats can't be sent to or read from a libSQL server"):
        server.execute("SELECT 1e308 * 10")
    with pytest.raises(sqlite3.DataError):
        server.execute("SELECT ?", (float("inf"),))


def test_errors_carry_primary_codes_only(server: AnyConnection) -> None:
    server.execute("CREATE TABLE t (x UNIQUE)")
    server.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(sqlite3.IntegrityError) as caught:
        server.execute("INSERT INTO t VALUES (1)")
    assert caught.value.sqlite_errorname == "SQLITE_CONSTRAINT"  # SQLITE_CONSTRAINT_UNIQUE locally


def test_a_script_with_a_syntax_error_runs_nothing(server: AnyConnection) -> None:
    server.execute("CREATE TABLE t (x)")
    with pytest.raises(sqlite3.OperationalError, match="syntax error"):
        server.executescript("INSERT INTO t VALUES (1); SELEC 2;")
    assert server.execute("SELECT count(*) FROM t").fetchone() == (0,)  # sqlite3 inserts the row


def test_tcl_parameter_names_are_refused(server: AnyConnection) -> None:
    with pytest.raises(sqlite3.OperationalError):
        server.execute("SELECT $a::b", {"a::b": 1})


def test_a_lone_word_in_a_script_is_skipped(server: AnyConnection) -> None:
    server.executescript("CREATE TABLE t (x);\nasdf;\nCREATE TABLE t2 (x);")  # sqlite3: syntax error near "asdf"
    assert server.execute("SELECT count(*) FROM sqlite_schema WHERE name IN ('t', 't2')").fetchone() == (2,)


def test_text_that_is_not_utf8_fails_the_request(server: AnyConnection) -> None:
    server.text_factory = bytes
    with pytest.raises(sqlite3.OperationalError, match="invalid utf-8"):  # sqlite3 returns the bytes
        server.execute("SELECT 'a' || ? || 'b'", (bytes([250]),))
    assert server.execute("SELECT 1").fetchone() == (1,)  # the connection stays usable
