"""The connection features a server can provide behave like sqlite3's: the trace callback, total_changes, the
foreign keys switch of setconfig()/getconfig(), and read-only connections (mode=ro)."""

import sqlite3
from collections.abc import Callable

import pytest

from pylibsql import AnyConnection

type Connect = Callable[..., AnyConnection]


# --- set_trace_callback ----------------------------------------------------------------------------------------------


def test_trace_callback(connect: Connect) -> None:
    connection = connect()  # legacy transaction control: sqlite3's own BEGIN and COMMIT are traced too
    seen: list[str] = []
    connection.set_trace_callback(seen.append)
    connection.execute("CREATE TABLE t (x, y)")
    connection.execute("INSERT INTO t VALUES (?, ?)", (1, "a'b"))
    connection.commit()
    connection.executemany("INSERT INTO t VALUES (?, ?)", [(2, None), (3.5, b"\x01")])
    connection.rollback()
    connection.executescript("SELECT 1; SELECT 2;")
    with pytest.raises(sqlite3.OperationalError):
        connection.execute("SELEC 1")  # never prepared: not traced
    with connection:
        connection.execute("UPDATE t SET x = :v WHERE y = :w", {"v": 5, "w": "a'b"})
    connection.set_trace_callback(None)
    connection.execute("SELECT 3")
    assert seen == [
        "CREATE TABLE t (x, y)",
        "BEGIN ",
        "INSERT INTO t VALUES (1, 'a''b')",
        "COMMIT",
        "BEGIN ",
        "INSERT INTO t VALUES (2, NULL)",
        "INSERT INTO t VALUES (3.5, x'01')",
        "ROLLBACK",
        "SELECT 1;",
        " SELECT 2;",
        "BEGIN ",
        "UPDATE t SET x = 5 WHERE y = 'a''b'",
        "COMMIT",
    ]


def test_trace_callback_traces_a_statement_that_fails_while_running(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x UNIQUE)")
    db.execute("INSERT INTO t VALUES (1)")
    seen: list[str] = []
    db.set_trace_callback(seen.append)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO t VALUES (?)", (1,))
    assert seen == ["INSERT INTO t VALUES (1)"]


def test_trace_callback_errors_are_ignored(db: AnyConnection) -> None:
    def broken(sql: str) -> None:
        raise ValueError(sql)

    db.set_trace_callback(broken)
    assert db.execute("SELECT 1").fetchone() == (1,)


# --- total_changes ---------------------------------------------------------------------------------------------------


def test_total_changes(db: AnyConnection) -> None:
    assert db.total_changes == 0
    db.execute("CREATE TABLE t (x)")
    assert db.total_changes == 0
    db.executemany("INSERT INTO t VALUES (?)", [(1,), (2,), (3,)])
    db.execute("UPDATE t SET x = x + 1 WHERE x > 1")
    assert db.total_changes == 5
    db.execute("DELETE FROM t")
    assert db.total_changes == 8


# --- setconfig and getconfig -----------------------------------------------------------------------------------------


def test_foreign_keys_switch(db: AnyConnection) -> None:
    fkey = sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE c (p REFERENCES p (id))")
    assert db.setconfig(fkey, False) is None
    assert db.getconfig(fkey) is False
    db.execute("INSERT INTO c VALUES (1)")
    db.setconfig(fkey)
    assert db.getconfig(fkey) is True
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
        db.execute("INSERT INTO c VALUES (2)")


def test_unknown_config(db: AnyConnection) -> None:
    with pytest.raises(ValueError, match="unknown config 'op': 999"):
        db.setconfig(999)
    with pytest.raises(ValueError, match="unknown config 'op': 999"):
        db.getconfig(999)
    with pytest.raises(TypeError):
        db.setconfig("x")  # ty: ignore[invalid-argument-type]


# --- read-only connections -------------------------------------------------------------------------------------------


@pytest.fixture
def read_only(connect: Connect) -> AnyConnection:
    writer = connect(autocommit=True)
    writer.execute("CREATE TABLE t (x)")
    writer.execute("INSERT INTO t VALUES (1)")
    return connect(read_only=True, autocommit=True)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (2)",
        "UPDATE t SET x = 2",
        "DELETE FROM t",
        "CREATE TABLE u (y)",
        "DROP TABLE t",
        "PRAGMA user_version = 3",
    ],
)
def test_read_only_refuses_writes(read_only: AnyConnection, sql: str) -> None:
    with pytest.raises(sqlite3.OperationalError, match="^attempt to write a readonly database$") as caught:
        read_only.execute(sql)
    assert caught.value.sqlite_errorname == "SQLITE_READONLY"
    with pytest.raises(sqlite3.OperationalError, match="^attempt to write a readonly database$"):
        read_only.execute(sql)  # the second time too, from what the connection remembers


def test_read_only_reads(read_only: AnyConnection) -> None:
    assert read_only.execute("SELECT x FROM t").fetchall() == [(1,)]
    assert read_only.execute("PRAGMA user_version").fetchone() == (0,)
    read_only.execute("BEGIN")
    assert read_only.execute("SELECT count(*) FROM t").fetchone() == (1,)
    read_only.execute("COMMIT")


def test_read_only_executemany(read_only: AnyConnection) -> None:
    with pytest.raises(sqlite3.OperationalError, match="^attempt to write a readonly database$"):
        read_only.executemany("INSERT INTO t VALUES (?)", [(2,), (3,)])
    read_only.executemany("INSERT INTO t VALUES (?)", [])  # no row, no write


def test_read_only_in_legacy_mode_begins_before_refusing(connect: Connect) -> None:
    writer = connect(autocommit=True)
    writer.execute("CREATE TABLE t (x)")
    connection = connect(read_only=True)
    with pytest.raises(sqlite3.OperationalError, match="^attempt to write a readonly database$"):
        connection.execute("INSERT INTO t VALUES (1)")
    assert connection.in_transaction  # as in sqlite3: the BEGIN ran, the INSERT didn't
    connection.rollback()
