"""Server errors as sqlite3 exceptions, for codes a test server rarely sends."""

import sqlite3

import pytest

from pylibsql import ConnectionLostError, StreamExpiredError, TransactionTimeoutError
from pylibsql._errors import from_hrana
from pylibsql._hrana import Error


@pytest.mark.parametrize(
    ("code", "cls", "errorcode"),
    [
        ("SQLITE_BUSY", sqlite3.OperationalError, sqlite3.SQLITE_BUSY),
        ("SQLITE_READONLY", sqlite3.OperationalError, sqlite3.SQLITE_READONLY),
        ("SQLITE_INTERNAL", sqlite3.InternalError, sqlite3.SQLITE_INTERNAL),
        ("SQLITE_CORRUPT", sqlite3.DatabaseError, sqlite3.SQLITE_CORRUPT),
        ("SQLITE_NOTADB", sqlite3.DatabaseError, sqlite3.SQLITE_NOTADB),
        ("SQLITE_AUTH", sqlite3.DatabaseError, sqlite3.SQLITE_AUTH),  # CPython's default
        ("SQLITE_TOOBIG", sqlite3.DataError, sqlite3.SQLITE_TOOBIG),
        ("SQLITE_MISMATCH", sqlite3.IntegrityError, sqlite3.SQLITE_MISMATCH),
        ("SQLITE_MISUSE", sqlite3.InterfaceError, sqlite3.SQLITE_MISUSE),
        ("SQLITE_RANGE", sqlite3.InterfaceError, sqlite3.SQLITE_RANGE),
        ("SQLITE_UNKNOWN", sqlite3.OperationalError, sqlite3.SQLITE_ERROR),
        ("SQL_INPUT_ERROR", sqlite3.OperationalError, sqlite3.SQLITE_ERROR),
        ("SQL_PARSE_ERROR", sqlite3.OperationalError, sqlite3.SQLITE_ERROR),
    ],
)
def test_sqlite_codes(code: str, cls: type, errorcode: int) -> None:
    error = from_hrana(Error("SQLite error: something", code))
    assert type(error) is cls
    assert str(error) == "something"
    assert (error.sqlite_errorcode, error.sqlite_errorname) == (errorcode, code if code.startswith("SQLITE_") and
                                                                 code != "SQLITE_UNKNOWN" else "SQLITE_ERROR")  # fmt: skip
    assert error.hrana_code == code  # ty: ignore[missing-attribute]


@pytest.mark.parametrize(
    ("code", "cls"),
    [
        ("STREAM_EXPIRED", StreamExpiredError),
        ("TRANSACTION_TIMEOUT", TransactionTimeoutError),
        ("ARGS_INVALID", sqlite3.ProgrammingError),
        ("ARGS_BOTH_POSITIONAL_AND_NAMED", sqlite3.ProgrammingError),
        ("RESPONSE_TOO_LARGE", sqlite3.OperationalError),
        ("SOMETHING_NEW", sqlite3.OperationalError),
        (None, sqlite3.OperationalError),
    ],
)
def test_server_codes(code: str | None, cls: type) -> None:
    error = from_hrana(Error("the server's words", code), http_status=400)
    assert type(error) is cls
    assert str(error) == "the server's words"
    assert not hasattr(error, "sqlite_errorcode")  # like sqlite3's own errors that don't come from SQLite
    assert (error.hrana_code, error.http_status) == (code, 400)


def test_many_statements_uses_sqlite3s_words() -> None:
    error = from_hrana(Error("SQL string contains more than one statement", "SQL_MANY_STATEMENTS"))
    assert type(error) is sqlite3.ProgrammingError
    assert str(error) == "You can only execute one statement at a time."


@pytest.mark.parametrize(
    ("message", "sql", "expected"),
    [
        ("syntax error around L1:6: `SELEC`", None, 'near "SELEC": syntax error'),
        ("unexpected end of input at (3, 1)", None, "incomplete input"),
        ('near RP, "None": syntax error at (1, 10)', None, 'near ")": syntax error'),
        ('near SET, "None": syntax error at (1, 11)', "update set x = 1", 'near "set": syntax error'),
        ('near EQ, "None": syntax error at (2, 13)', "SELECT 1\nWHERE x = = 1", 'near "=": syntax error'),
        ("non-terminated literal at (1, 8)", "SELECT 'a b", 'unrecognized token: "\'a b"'),
        ("non-terminated literal at (1, 8)", None, "non-terminated literal at (1, 8)"),
        ("malformed blob literal at (1, 8)", "SELECT x'0g', 1", "unrecognized token: \"x'0g'\""),
        ("bad number at (1, 8)", "SELECT 1e + 1", 'unrecognized token: "1e"'),
        ("bad variable name at (1, 8)", "SELECT $", 'unrecognized token: "$"'),
        ("unsupported statement: ATTACH 'x' AS x", "ATTACH 'x' AS x", "unsupported statement: ATTACH 'x' AS x"),
    ],
)
def test_parse_errors_in_sqlites_words(message: str, sql: str | None, expected: str) -> None:
    error = from_hrana(Error(f"SQL string could not be parsed: {message}", "SQL_PARSE_ERROR"), sql=sql)
    assert str(error) == expected


def test_input_errors_lose_the_offset() -> None:
    error = from_hrana(Error("SQL input error: no such column: nope (at offset 7)", "SQL_INPUT_ERROR"))
    assert str(error) == "no such column: nope"


def test_connection_lost_is_operational() -> None:
    assert issubclass(ConnectionLostError, sqlite3.OperationalError)
