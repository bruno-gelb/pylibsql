"""Errors match sqlite3's: each statement below fails on stdlib sqlite3 (in memory, same schema) and on the backend
under test, and both must raise the same class with the same message and the same primary error code."""

import sqlite3

import pytest

from pylibsql import AnyConnection

SCHEMA = [
    "PRAGMA foreign_keys = ON",
    "CREATE TABLE p (id INTEGER PRIMARY KEY)",
    "CREATE TABLE t (id INTEGER PRIMARY KEY, x UNIQUE NOT NULL, y CHECK (y > 0), p REFERENCES p (id))",
    "CREATE TABLE s (x INTEGER) STRICT",
    "CREATE VIEW v AS SELECT 1",
    "CREATE TRIGGER tr BEFORE DELETE ON p BEGIN SELECT RAISE(ABORT, 'not from this table'); END",
    "INSERT INTO p VALUES (1)",
    "INSERT INTO t (x, y) VALUES (1, 1)",
]

SYNTAX_ERRORS = [
    "SELEC 1",
    "SELECT * FORM t",
    "SELECT 1 2",
    "DELETE t",
    "SELECT 1.2.3",
    "SELECT 1)",
    "INSERT INTO t VALUES (1,)",
    "CREATE TABLE (x)",
    "update SET x = 1",
    "UPDATE t set x = 1 Set",
    "SELECT 1 FROM t WHERE x = = 1",
    "SELECT 1\nFROM t\nWHERE x = = 1",
    "CREATE TABLE u (x INT PRIMARY)",
    "SELECT count(*, 1)",
]
INCOMPLETE = [
    "SELECT 1 FROM",
    "SELECT (1",
    "SELECT 1,",
    "SELECT * FROM t WHERE",
    "SELECT\n1 +\n",
    "WITH",
    "SELECT CASE",
]
UNRECOGNIZED_TOKENS = [
    "SELECT 'a",
    "SELECT 'it''s",
    'SELECT "a',
    "SELECT [a",
    "SELECT `a",
    "SELECT x'0",
    "SELECT x'0g'",
    "SELECT #",
    "SELECT $",
    "SELECT :",
    "SELECT 0x",
    "SELECT 1e",
    "SELECT !",
    "SELECT 1,\n  'unterminated\n",
]
SQLITE_ERRORS = [
    "SELECT * FROM nope",
    "DROP TABLE nope",
    "SELECT nope FROM t",
    "SELECT 1 FROM t GROUP BY nope",
    "CREATE TABLE t (x)",
    "INSERT INTO v VALUES (1)",
    "SELECT abs(-9223372036854775808)",
    "SELECT json('{')",
    "SELECT nofunc(1)",
    "SELECT substr()",
    "SELECT count(DISTINCT)",
    "SELECT x FROM t, t",
    "SELECT RAISE(IGNORE)",
    "SELECT * FROM t WHERE x MATCH 'a'",
    "ROLLBACK",
    "COMMIT",
]
CONSTRAINTS = [
    "INSERT INTO t (x) VALUES (1)",
    "INSERT INTO t (id, x) VALUES (1, 9)",
    "INSERT INTO t (x, y) VALUES (2, -1)",
    "INSERT INTO t (x, y) VALUES (NULL, 1)",
    "INSERT INTO t (x, p) VALUES (3, 99)",
    "INSERT INTO s VALUES ('abc')",
    "DELETE FROM p",
]
TOO_BIG = ["SELECT zeroblob(-1), randomblob(1e12)"]


def setup(connection: AnyConnection) -> AnyConnection:
    for statement in SCHEMA:
        connection.execute(statement)
    return connection


def failure(connection: AnyConnection, sql: str) -> tuple[type, str, int | None]:
    """What executing `sql` raises: the class, the message and SQLite's primary result code."""
    with pytest.raises(sqlite3.Error) as caught:
        connection.execute(sql)
    code = getattr(caught.value, "sqlite_errorcode", None)
    return type(caught.value), str(caught.value), None if code is None else code & 0xFF


@pytest.fixture(scope="module")
def reference() -> sqlite3.Connection:
    """stdlib sqlite3: what each statement must raise."""
    connection = sqlite3.connect(":memory:", autocommit=True)
    setup(connection)
    return connection


@pytest.fixture
def schema(db: AnyConnection) -> AnyConnection:
    return setup(db)


@pytest.mark.parametrize(
    "sql", SYNTAX_ERRORS + INCOMPLETE + UNRECOGNIZED_TOKENS + SQLITE_ERRORS + CONSTRAINTS + TOO_BIG
)
def test_same_error_as_sqlite3(schema: AnyConnection, reference: sqlite3.Connection, sql: str) -> None:
    assert failure(schema, sql) == failure(reference, sql)


def test_error_codes(schema: AnyConnection, backend: str) -> None:
    with pytest.raises(sqlite3.IntegrityError) as caught:
        schema.execute("INSERT INTO t (x) VALUES (1)")
    error = caught.value
    if backend == "remote":
        # the server sends primary codes only
        assert (error.sqlite_errorcode, error.sqlite_errorname) == (sqlite3.SQLITE_CONSTRAINT, "SQLITE_CONSTRAINT")
        assert error.hrana_code == "SQLITE_CONSTRAINT"  # ty: ignore[missing-attribute]
    else:
        assert (error.sqlite_errorcode, error.sqlite_errorname) == (2067, "SQLITE_CONSTRAINT_UNIQUE")

    with pytest.raises(sqlite3.OperationalError) as caught:
        schema.execute("SELECT * FROM nope")
    assert (caught.value.sqlite_errorcode, caught.value.sqlite_errorname) == (sqlite3.SQLITE_ERROR, "SQLITE_ERROR")


def test_errors_in_executemany_and_executescript(schema: AnyConnection, reference: sqlite3.Connection) -> None:
    for connection in (schema, reference):
        with pytest.raises(sqlite3.IntegrityError, match="^UNIQUE constraint failed: t.x$"):
            connection.executemany("INSERT INTO t (x) VALUES (?)", [(5,), (1,)])
        # after a `;`, libsql-server's parser may name the token after the one SQLite names ("2", not "SELEC")
        with pytest.raises(sqlite3.OperationalError, match='^near "(SELEC|2)": syntax error$'):
            connection.executescript("SELECT 1;\nSELEC 2;")
        with pytest.raises(sqlite3.OperationalError, match="^no such table: nope$"):
            connection.executescript("SELECT 1; SELECT * FROM nope;")
