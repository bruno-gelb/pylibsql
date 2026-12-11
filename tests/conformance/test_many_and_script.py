"""executemany(), executescript() and complete_statement() behave like sqlite3's."""

import sqlite3
from collections.abc import Callable

import pytest

import pylibsql
from pylibsql import AnyConnection

type Connect = Callable[..., AnyConnection]


@pytest.fixture
def table(db: AnyConnection) -> AnyConnection:
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, x UNIQUE)")
    return db


def xs(db: AnyConnection) -> list[int]:
    return [x for (x,) in db.execute("SELECT x FROM t ORDER BY id")]


# --- executemany -----------------------------------------------------------------------------------------------------


def test_executemany(table: AnyConnection) -> None:
    cursor = table.cursor()
    assert cursor.executemany("INSERT INTO t (x) VALUES (?)", [(1,), (2,), (3,)]) is cursor
    assert cursor.rowcount == 3
    assert cursor.lastrowid is None  # executemany leaves it as it was
    assert cursor.description is None
    assert cursor.fetchall() == []
    assert xs(table) == [1, 2, 3]
    assert table.execute("SELECT 1").lastrowid == 3  # but the connection's last rowid moved on


def test_executemany_leaves_lastrowid_and_clears_description(table: AnyConnection) -> None:
    cursor = table.execute("INSERT INTO t (x) VALUES (1)")
    cursor.executemany("INSERT INTO t (x) VALUES (?)", [(2,)])
    assert cursor.lastrowid == 1
    cursor.execute("SELECT 1 AS a")
    cursor.executemany("INSERT INTO t (x) VALUES (?)", [(3,)])
    assert cursor.description is None


def test_executemany_parameter_sources(table: AnyConnection) -> None:
    table.executemany("INSERT INTO t (x) VALUES (:v)", [{"v": 1}, {"v": 2}])
    table.executemany("INSERT INTO t (x) VALUES (?)", ((n,) for n in (3, 4)))
    assert xs(table) == [1, 2, 3, 4]


def test_executemany_rowcount(table: AnyConnection) -> None:
    table.executemany("INSERT INTO t (x) VALUES (?)", [(1,), (2,), (3,)])
    assert table.executemany("UPDATE t SET x = x + 10 WHERE x = ?", [(1,), (99,), (3,)]).rowcount == 2
    assert table.executemany("DELETE FROM t WHERE x = ?", [(99,)]).rowcount == 0
    assert table.executemany("INSERT INTO t (x) VALUES (?)", []).rowcount == 0
    assert table.executemany("WITH a AS (SELECT ?) INSERT INTO t (x) SELECT * FROM a", [(5,)]).rowcount == -1
    assert table.executemany("-- c\nINSERT INTO t (x) VALUES (?)", [(6,)]).rowcount == 1


def test_executemany_stops_at_the_first_failing_row(table: AnyConnection) -> None:
    cursor = table.cursor()
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed: t.x"):
        cursor.executemany("INSERT INTO t (x) VALUES (?)", [(1,), (2,), (1,), (3,)])
    assert xs(table) == [1, 2]  # autocommit: the rows before it stay
    assert cursor.rowcount == -1


def test_executemany_bad_parameters_in_the_middle(table: AnyConnection) -> None:
    with pytest.raises(sqlite3.ProgrammingError, match="uses 1, and there are 2 supplied"):
        table.executemany("INSERT INTO t (x) VALUES (?)", [(1,), (2,), (3, 4), (5,)])
    assert xs(table) == [1, 2]
    with pytest.raises(sqlite3.ProgrammingError, match="type 'object' is not supported"):
        table.executemany("INSERT INTO t (x) VALUES (?)", [(object(),)])


@pytest.mark.parametrize("sql", ["SELECT ?", "BEGIN", "", "-- only a comment"])
def test_executemany_refuses_read_only_statements(table: AnyConnection, sql: str) -> None:
    with pytest.raises(sqlite3.ProgrammingError, match="^executemany\\(\\) can only execute DML statements.$"):
        table.executemany(sql, [])
    assert not table.in_transaction


def test_executemany_takes_ddl_and_pragmas(table: AnyConnection) -> None:
    table.executemany("CREATE TABLE u (y)", [()])
    assert table.executemany("PRAGMA user_version = 3", [()]).rowcount == -1
    assert table.execute("PRAGMA user_version").fetchone() == (3,)


def test_executemany_refuses_two_statements(table: AnyConnection) -> None:
    with pytest.raises(sqlite3.ProgrammingError, match="^You can only execute one statement at a time.$"):
        table.executemany("INSERT INTO t (x) VALUES (?); SELECT 1", [(1,)])


def test_executemany_argument_errors(table: AnyConnection) -> None:
    with pytest.raises(TypeError, match="executemany\\(\\) argument 1 must be str, not int"):
        table.executemany(1, [])  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError, match="'int' object is not iterable"):
        table.executemany("INSERT INTO t (x) VALUES (?)", 5)  # ty: ignore[invalid-argument-type]


def test_executemany_begins_in_legacy_mode(connect: Connect) -> None:
    connection = connect()
    connection.execute("CREATE TABLE t (x)")
    connection.executemany("INSERT INTO t VALUES (?)", [(1,), (2,)])
    assert connection.in_transaction
    connection.rollback()
    assert connection.execute("SELECT count(*) FROM t").fetchone() == (0,)
    connection.executemany("INSERT INTO t VALUES (?)", [])  # sqlite3 begins before looking at the rows
    assert connection.in_transaction


def test_executemany_many_rows(table: AnyConnection) -> None:
    assert table.executemany("INSERT INTO t (x) VALUES (?)", [(n,) for n in range(2000)]).rowcount == 2000
    assert table.execute("SELECT count(*), sum(x) FROM t").fetchone() == (2000, sum(range(2000)))


# --- executescript ---------------------------------------------------------------------------------------------------


def test_executescript(db: AnyConnection) -> None:
    cursor = db.cursor()
    script = """
        CREATE TABLE t (x);  -- a comment
        INSERT INTO t VALUES (1);
        /* another */ INSERT INTO t VALUES ('a;b');
        SELECT * FROM t;
        CREATE TRIGGER tr AFTER INSERT ON t BEGIN INSERT INTO t VALUES (new.x || '!'); END;
        INSERT INTO t VALUES (2)
    """
    assert cursor.executescript(script) is cursor
    assert cursor.fetchall() == []
    assert cursor.rowcount == -1
    assert cursor.description is None
    assert sorted(map(str, db.execute("SELECT x FROM t").fetchall())) == ["('2!',)", "('a;b',)", "(1,)", "(2,)"]


def test_executescript_keeps_the_cursor_state(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    cursor = db.execute("INSERT INTO t VALUES (1)")
    cursor.executescript("SELECT 1")
    assert (cursor.rowcount, cursor.lastrowid) == (1, 1)
    cursor.execute("SELECT 1 AS a")
    cursor.executescript("SELECT 2")
    assert cursor.description == (("a", None, None, None, None, None, None),)
    assert cursor.fetchall() == [(1,)]  # even the rows not fetched yet


def test_executescript_updates_the_last_rowid(db: AnyConnection) -> None:
    db.executescript("CREATE TABLE t (x); INSERT INTO t VALUES (1); INSERT INTO t VALUES (2);")
    assert db.execute("SELECT 1").lastrowid == 2


def test_executescript_stops_at_a_failing_statement(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    with pytest.raises(sqlite3.OperationalError, match="no such table: nope"):
        db.executescript("INSERT INTO t VALUES (1); INSERT INTO nope VALUES (1); INSERT INTO t VALUES (2);")
    assert db.execute("SELECT x FROM t").fetchall() == [(1,)]
    assert not db.in_transaction


def test_executescript_syntax_error(db: AnyConnection, backend: str) -> None:
    db.execute("CREATE TABLE t (x)")
    with pytest.raises(sqlite3.OperationalError):
        db.executescript("INSERT INTO t VALUES (1); SELEC 1; INSERT INTO t VALUES (2);")
    # SQLite runs the statements before the bad one; libsql-server parses the whole script first and runs none
    assert db.execute("SELECT count(*) FROM t").fetchone() == ((0,) if backend == "remote" else (1,))


def test_executescript_commits_first_in_legacy_mode(connect: Connect) -> None:
    connection = connect()
    other = connect(autocommit=True)
    connection.execute("CREATE TABLE t (x)")
    connection.execute("INSERT INTO t VALUES (1)")
    assert connection.in_transaction
    connection.executescript("INSERT INTO t VALUES (2)")
    assert not connection.in_transaction
    assert other.execute("SELECT count(*) FROM t").fetchone() == (2,)


def test_executescript_stays_in_the_transaction_with_autocommit_false(connect: Connect) -> None:
    connection = connect(autocommit=False)
    connection.execute("CREATE TABLE t (x)")
    connection.executescript("INSERT INTO t VALUES (1); INSERT INTO t VALUES (2);")
    assert connection.in_transaction
    connection.rollback()
    with pytest.raises(sqlite3.OperationalError, match="no such table: t"):
        connection.execute("SELECT * FROM t")


def test_executescript_runs_as_written_with_autocommit_true(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    db.execute("BEGIN")
    db.executescript("INSERT INTO t VALUES (1)")
    assert db.in_transaction
    db.executescript("ROLLBACK; BEGIN IMMEDIATE; INSERT INTO t VALUES (2);")
    assert db.in_transaction
    db.executescript("COMMIT")
    assert db.execute("SELECT x FROM t").fetchall() == [(2,)]


def test_executescript_argument_errors(db: AnyConnection) -> None:
    with pytest.raises(TypeError, match="executescript\\(\\) argument must be str, not int"):
        db.executescript(1)  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError, match="embedded null character"):
        db.executescript("SELECT 1;\0 SELECT 2")
    with pytest.raises(UnicodeEncodeError):
        db.executescript("SELECT '\ud800'")


def test_executescript_empty(db: AnyConnection) -> None:
    assert db.executescript("").fetchall() == []
    assert db.executescript("-- nothing").fetchall() == []


def test_complete_statement() -> None:
    assert pylibsql.complete_statement is sqlite3.complete_statement
