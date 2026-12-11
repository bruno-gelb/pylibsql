"""Transaction control behaves like sqlite3's in all three modes: legacy (the default), autocommit=False and
autocommit=True. What a transaction did is checked through `in_transaction` and through a second connection, which
sees only committed rows."""

import sqlite3
from collections.abc import Callable

import pytest

from pylibsql import AnyConnection

type Connect = Callable[..., AnyConnection]


@pytest.fixture
def other(connect: Connect) -> AnyConnection:
    """A second connection to the same database, with a table t (x) in it."""
    connection = connect(autocommit=True)
    connection.execute("CREATE TABLE t (x)")
    return connection


def count(connection: AnyConnection) -> int:
    return connection.execute("SELECT count(*) FROM t").fetchone()[0]


# --- legacy transaction control (the default) ------------------------------------------------------------------------


def test_legacy_is_the_default(connect: Connect) -> None:
    connection = connect()
    assert connection.autocommit == sqlite3.LEGACY_TRANSACTION_CONTROL
    assert connection.isolation_level == ""


def test_legacy_begins_before_dml_only(connect: Connect, other: AnyConnection) -> None:
    connection = connect()
    connection.execute("SELECT * FROM t")
    connection.execute("CREATE TABLE u (y)")
    assert not connection.in_transaction  # neither a query nor DDL begins a transaction

    connection.execute("INSERT INTO t VALUES (1)")
    assert connection.in_transaction
    assert count(other) == 0
    connection.execute("UPDATE t SET x = 2")
    connection.commit()
    assert not connection.in_transaction
    assert count(other) == 1
    connection.commit()  # nothing to commit: fine


def test_legacy_rollback(connect: Connect, other: AnyConnection) -> None:
    connection = connect()
    connection.execute("INSERT INTO t VALUES (1)")
    connection.rollback()
    assert not connection.in_transaction
    assert count(connection) == 0


def test_legacy_isolation_level_none_is_autocommit(connect: Connect, other: AnyConnection) -> None:
    connection = connect(isolation_level=None)
    connection.execute("INSERT INTO t VALUES (1)")
    assert not connection.in_transaction
    assert count(other) == 1


def test_setting_isolation_level_none_commits(connect: Connect, other: AnyConnection) -> None:
    connection = connect()
    connection.execute("INSERT INTO t VALUES (1)")
    connection.isolation_level = None
    assert not connection.in_transaction
    assert count(other) == 1
    connection.execute("INSERT INTO t VALUES (2)")
    assert count(other) == 2


@pytest.mark.parametrize(
    ("value", "stored"), [("", ""), ("deferred", "DEFERRED"), ("Immediate", "IMMEDIATE"), ("EXCLUSIVE", "EXCLUSIVE")]
)
def test_isolation_levels(connect: Connect, other: AnyConnection, value: str, stored: str) -> None:
    connection = connect(isolation_level=value)
    assert connection.isolation_level == stored
    connection.execute("INSERT INTO t VALUES (1)")
    assert connection.in_transaction
    connection.commit()
    connection.isolation_level = value.lower()  # ty: ignore[invalid-assignment]
    assert connection.isolation_level == stored


def test_bad_isolation_levels(connect: Connect) -> None:
    connection = connect()
    with pytest.raises(ValueError, match="isolation_level string must be '', 'DEFERRED', 'IMMEDIATE', or 'EXCLUSIVE'"):
        connection.isolation_level = "SERIALIZABLE"  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError, match="isolation_level must be str or None"):
        connection.isolation_level = 1  # ty: ignore[invalid-assignment]
    with pytest.raises(ValueError, match="isolation_level string must be"):
        connect(isolation_level="SERIALIZABLE")


def test_legacy_context_manager(connect: Connect, other: AnyConnection) -> None:
    connection = connect()
    with pytest.raises(KeyError), connection:
        connection.execute("INSERT INTO t VALUES (1)")
        raise KeyError
    assert count(other) == 0
    with connection:
        connection.execute("INSERT INTO t VALUES (1)")
    assert not connection.in_transaction
    assert count(other) == 1


def test_legacy_close_does_not_commit(connect: Connect, other: AnyConnection) -> None:
    connection = connect()
    connection.execute("INSERT INTO t VALUES (1)")
    connection.close()
    assert count(other) == 0


# --- autocommit=False ------------------------------------------------------------------------------------------------


def test_manual_commit_mode_is_always_in_a_transaction(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    assert connection.in_transaction
    connection.execute("INSERT INTO t VALUES (1)")
    assert count(other) == 0
    connection.commit()
    assert connection.in_transaction  # the next one is open already
    assert count(other) == 1

    connection.execute("INSERT INTO t VALUES (2)")
    connection.rollback()
    assert connection.in_transaction
    assert count(connection) == 1


def test_manual_commit_mode_even_a_query_is_in_the_transaction(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    assert count(connection) == 0
    assert connection.in_transaction
    connection.execute("CREATE TABLE u (y)")
    connection.rollback()
    with pytest.raises(sqlite3.OperationalError, match="no such table: u"):
        connection.execute("SELECT * FROM u")


def test_manual_commit_mode_close_rolls_back(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    connection.execute("INSERT INTO t VALUES (1)")
    connection.close()
    assert count(other) == 0


def test_manual_commit_mode_explicit_begin_fails(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    with pytest.raises(sqlite3.OperationalError, match="cannot start a transaction within a transaction"):
        connection.execute("BEGIN")


def test_manual_commit_mode_explicit_commit_leaves_autocommit_until_commit(
    connect: Connect, other: AnyConnection
) -> None:
    connection = connect(autocommit=False)
    connection.execute("INSERT INTO t VALUES (1)")
    connection.execute("COMMIT")
    assert not connection.in_transaction
    connection.execute("INSERT INTO t VALUES (2)")  # no transaction until commit() or rollback()
    assert count(other) == 2
    with pytest.raises(sqlite3.OperationalError, match="cannot commit - no transaction is active"):
        connection.commit()
    assert not connection.in_transaction
    with pytest.raises(sqlite3.OperationalError, match="cannot rollback - no transaction is active"):
        connection.rollback()


def test_manual_commit_mode_context_manager(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    with pytest.raises(KeyError), connection:
        connection.execute("INSERT INTO t VALUES (1)")
        raise KeyError
    assert connection.in_transaction
    assert count(other) == 0
    with connection:
        connection.execute("INSERT INTO t VALUES (1)")
    assert count(other) == 1
    assert connection.in_transaction


def test_manual_commit_mode_keeps_isolation_level(connect: Connect) -> None:
    assert connect(autocommit=False, isolation_level="IMMEDIATE").isolation_level == "IMMEDIATE"


# --- switching autocommit --------------------------------------------------------------------------------------------


def test_switching_to_autocommit_commits(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    connection.execute("INSERT INTO t VALUES (1)")
    connection.autocommit = True
    assert not connection.in_transaction
    assert count(other) == 1


def test_switching_to_manual_commit_begins(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=True)
    connection.autocommit = False
    assert connection.in_transaction
    connection.execute("INSERT INTO t VALUES (1)")
    assert count(other) == 0
    connection.rollback()
    assert count(connection) == 0


def test_switching_to_legacy_keeps_the_transaction(connect: Connect, other: AnyConnection) -> None:
    connection = connect(autocommit=False)
    connection.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
    assert connection.in_transaction
    connection.execute("INSERT INTO t VALUES (1)")
    assert count(other) == 0
    connection.commit()
    assert not connection.in_transaction
    assert count(other) == 1


@pytest.mark.parametrize("value", [1, 0, 2, "yes", None])
def test_bad_autocommit(connect: Connect, value: object) -> None:
    message = "autocommit must be True, False, or sqlite3.LEGACY_TRANSACTION_CONTROL"
    connection = connect()
    with pytest.raises(ValueError, match=message):
        connection.autocommit = value  # ty: ignore[invalid-assignment]
    with pytest.raises(ValueError, match=message):
        connect(autocommit=value)
