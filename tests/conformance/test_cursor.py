"""Connections and cursors behave like stdlib sqlite3: each test runs on sqlite3, pylibsql on a file and pylibsql on
libsql-server, and asserts what sqlite3 does."""

import sqlite3
from collections.abc import Callable

import pytest

import pylibsql
from pylibsql import AnyConnection

COLUMNS_ONLY = (None,) * 6


@pytest.fixture
def table(db: AnyConnection) -> AnyConnection:
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, x UNIQUE)")
    return db


def test_execute_returns_the_cursor(db: AnyConnection) -> None:
    cursor = db.cursor()
    assert cursor.execute("SELECT 1") is cursor
    assert db.execute("SELECT 1").connection is db


def test_a_new_cursor(db: AnyConnection) -> None:
    cursor = db.cursor()
    assert cursor.description is None
    assert cursor.rowcount == -1
    assert cursor.lastrowid is None
    assert cursor.arraysize == 1
    assert cursor.fetchone() is None
    assert cursor.fetchall() == []


def test_select_rows_and_description(db: AnyConnection) -> None:
    cursor = db.execute("SELECT 1 AS a, 'two' AS \"b c\", 3.5, NULL, x'00ff'")
    assert cursor.description == (
        ("a", *COLUMNS_ONLY),
        ("b c", *COLUMNS_ONLY),
        ("3.5", *COLUMNS_ONLY),
        ("NULL", *COLUMNS_ONLY),
        ("x'00ff'", *COLUMNS_ONLY),
    )
    assert cursor.fetchall() == [(1, "two", 3.5, None, b"\x00\xff")]
    assert cursor.rowcount == -1


def test_fetchone_fetchmany_fetchall(db: AnyConnection) -> None:
    three = "SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3"
    cursor = db.execute(three)
    assert cursor.fetchone() == (1,)
    assert cursor.fetchall() == [(2,), (3,)]
    assert cursor.fetchone() is None

    cursor.execute(three)
    assert cursor.fetchmany() == [(1,)]
    assert cursor.fetchmany(5) == [(2,), (3,)]
    assert cursor.fetchmany() == []

    cursor.arraysize = 2
    cursor.execute(three)
    assert cursor.fetchmany() == [(1,), (2,)]


def test_iteration(db: AnyConnection) -> None:
    assert list(db.execute("SELECT 1 UNION ALL SELECT 2")) == [(1,), (2,)]
    cursor = db.execute("SELECT 1")
    assert next(cursor) == (1,)
    with pytest.raises(StopIteration):
        next(cursor)


def test_rows_with_null_values_iterate(db: AnyConnection) -> None:
    assert list(db.execute("SELECT NULL UNION ALL SELECT NULL")) == [(None,), (None,)]


def test_rowcount_and_lastrowid(table: AnyConnection) -> None:
    cursor = table.execute("INSERT INTO t (x) VALUES (10)")
    assert (cursor.rowcount, cursor.lastrowid) == (1, 1)
    assert cursor.description is None
    assert cursor.fetchall() == []

    cursor = table.execute("INSERT INTO t (x) VALUES (20), (30)")
    assert (cursor.rowcount, cursor.lastrowid) == (2, 3)

    cursor = table.execute("SELECT * FROM t")
    assert cursor.rowcount == -1
    assert cursor.lastrowid == 3  # the connection's, unchanged

    cursor = table.execute("INSERT OR IGNORE INTO t (x) VALUES (10)")
    assert (cursor.rowcount, cursor.lastrowid) == (0, 3)

    cursor = table.execute("UPDATE t SET x = x + 1")
    assert (cursor.rowcount, cursor.lastrowid) == (3, 3)

    cursor = table.execute("REPLACE INTO t (id, x) VALUES (2, 7)")
    assert (cursor.rowcount, cursor.lastrowid) == (1, 2)

    cursor = table.execute("  -- a comment\n /* and another */ delete from t where id = 3")
    assert cursor.rowcount == 1


def test_rowcount_with_returning(table: AnyConnection) -> None:
    table.execute("INSERT INTO t (x) VALUES (1), (2), (3)")
    cursor = table.execute("UPDATE t SET x = x * 10 RETURNING x")
    assert sorted(cursor.fetchall()) == [(10,), (20,), (30,)]
    assert cursor.rowcount == 3
    assert cursor.description == (("x", *COLUMNS_ONLY),)


def test_rowcount_is_not_counted_for_with_insert(table: AnyConnection) -> None:
    cursor = table.execute("WITH a AS (SELECT 5) INSERT INTO t (x) SELECT * FROM a")
    assert cursor.rowcount == -1
    assert cursor.lastrowid == 1


def test_ddl(db: AnyConnection) -> None:
    cursor = db.execute("CREATE TABLE t (x)")
    assert (cursor.rowcount, cursor.lastrowid, cursor.description) == (-1, 0, None)
    assert db.execute("DROP TABLE t").rowcount == -1


@pytest.mark.parametrize("sql", ["", "   ", "-- only a comment", "/* only a comment */"])
def test_empty_statement_is_a_no_op(db: AnyConnection, sql: str) -> None:
    cursor = db.execute(sql)
    assert cursor.description is None
    assert cursor.rowcount == -1
    assert cursor.fetchall() == []


@pytest.mark.parametrize("sql", ["SELECT 1;", "SELECT 1; ", "SELECT 1; -- comment"])
def test_one_statement_with_a_trailing_semicolon(db: AnyConnection, sql: str) -> None:
    assert db.execute(sql).fetchall() == [(1,)]


def test_two_statements_are_refused(db: AnyConnection) -> None:
    with pytest.raises(sqlite3.ProgrammingError, match="^You can only execute one statement at a time.$"):
        db.execute("SELECT 1; SELECT 2")


def test_sql_must_be_a_string(db: AnyConnection) -> None:
    with pytest.raises(TypeError, match="execute\\(\\) argument 1 must be str, not int"):
        db.execute(1)  # ty: ignore[invalid-argument-type]


def test_errors_are_sqlite3_exceptions(db: AnyConnection) -> None:
    with pytest.raises(sqlite3.OperationalError, match="no such table: nope"):
        db.execute("SELECT * FROM nope")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed: t.x"):
        db.execute("CREATE TABLE t (x UNIQUE)")
        db.execute("INSERT INTO t VALUES (1)")
        db.execute("INSERT INTO t VALUES (1)")


def test_positional_and_named_parameters(db: AnyConnection) -> None:
    assert db.execute("SELECT ?, ?", (1, "a")).fetchall() == [(1, "a")]
    assert db.execute("SELECT ?, ?", [None, b"\x01"]).fetchall() == [(None, b"\x01")]
    assert db.execute("SELECT :p, :p + 1", {"p": 1}).fetchall() == [(1, 2)]


def test_closed_cursor(db: AnyConnection) -> None:
    cursor = db.execute("SELECT 1")
    cursor.close()
    for call in (lambda: cursor.execute("SELECT 1"), cursor.fetchone, cursor.fetchall, cursor.fetchmany):
        with pytest.raises(sqlite3.ProgrammingError, match="^Cannot operate on a closed cursor.$"):
            call()


def test_closed_connection(db: AnyConnection) -> None:
    cursor = db.cursor()
    db.close()
    db.close()  # twice is fine
    for call in (lambda: db.execute("SELECT 1"), db.cursor, db.commit, lambda: cursor.execute("SELECT 1")):
        with pytest.raises(sqlite3.ProgrammingError, match="^Cannot operate on a closed database.$"):
            call()


def test_explicit_transaction(connect: Callable[..., AnyConnection], db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    assert not db.in_transaction
    db.execute("BEGIN IMMEDIATE")
    assert db.in_transaction
    db.execute("INSERT INTO t VALUES (1)")
    db.execute("ROLLBACK")
    assert not db.in_transaction
    assert db.execute("SELECT count(*) FROM t").fetchone() == (0,)

    db.execute("BEGIN")
    db.execute("INSERT INTO t VALUES (1)")
    db.execute("COMMIT")
    assert not db.in_transaction
    assert db.execute("SELECT count(*) FROM t").fetchone() == (1,)


def test_commit_and_rollback_do_nothing_in_autocommit_mode(db: AnyConnection) -> None:
    db.commit()
    db.rollback()
    assert not db.in_transaction
    db.execute("BEGIN")
    db.commit()
    assert db.in_transaction  # only an explicit COMMIT ends a transaction an explicit BEGIN opened
    db.rollback()
    assert db.in_transaction
    db.execute("ROLLBACK")
    assert not db.in_transaction


def test_another_connection_sees_only_committed_rows(connect: Callable[..., AnyConnection], db: AnyConnection) -> None:
    other = connect(autocommit=True)
    db.execute("CREATE TABLE t (x)")
    db.execute("BEGIN IMMEDIATE")
    db.execute("INSERT INTO t VALUES (1)")
    assert other.execute("SELECT count(*) FROM t").fetchone() == (0,)
    db.execute("COMMIT")
    assert other.execute("SELECT count(*) FROM t").fetchone() == (1,)


def test_context_manager_does_nothing_in_autocommit_mode(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    with db:
        db.execute("BEGIN")
        db.execute("INSERT INTO t VALUES (1)")
    assert db.in_transaction
    db.execute("ROLLBACK")


def test_row_factory(db: AnyConnection) -> None:
    db.row_factory = lambda cursor, row: {d[0]: v for d, v in zip(cursor.description, row, strict=True)}
    assert db.execute("SELECT 1 AS a, 2 AS b").fetchone() == {"a": 1, "b": 2}
    cursor = db.cursor()
    cursor.row_factory = None
    assert cursor.execute("SELECT 1 AS a").fetchone() == (1,)


def test_module_surface() -> None:
    assert pylibsql.apilevel == "2.0"
    assert pylibsql.paramstyle == "qmark"
    for name in ("Warning", "Error", "InterfaceError", "DatabaseError", "DataError", "OperationalError",
                 "IntegrityError", "InternalError", "ProgrammingError", "NotSupportedError"):  # fmt: skip
        assert getattr(pylibsql, name) is getattr(sqlite3, name)
    assert issubclass(pylibsql.ConnectionLostError, sqlite3.OperationalError)
