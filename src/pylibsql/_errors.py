"""Exceptions: stdlib sqlite3's own classes, plus a few OperationalError subclasses only a server can raise.

pylibsql raises sqlite3's exception classes (`pylibsql.IntegrityError is sqlite3.IntegrityError`), so `except
sqlite3.IntegrityError` keeps working when the database moves to a server.
"""

import re
import sqlite3

from pylibsql import _hrana as hrana


class ConnectionLostError(sqlite3.OperationalError):
    """The server could not be reached, or the connection broke or timed out while waiting for its answer.

    When it broke after the request was sent, the statement may or may not have run on the server; an open
    transaction is gone either way.
    """


class StreamExpiredError(sqlite3.OperationalError):
    """The server closed the connection's stream after it sat idle (libsql-server: 10 s), so an open transaction
    was rolled back."""


class TransactionTimeoutError(sqlite3.OperationalError):
    """The server rolled back a transaction that held the write lock too long (libsql-server: 5 s)."""


_BY_HRANA_CODE: dict[str, type[sqlite3.Error]] = {
    "STREAM_EXPIRED": StreamExpiredError,
    "TRANSACTION_TIMEOUT": TransactionTimeoutError,
}

# SQLite's primary result codes, mapped the way CPython's sqlite3 maps them (Modules/_sqlite/util.c)
_BY_SQLITE_CODE: dict[str, type[sqlite3.Error]] = {
    "SQLITE_INTERNAL": sqlite3.InternalError,
    "SQLITE_NOTFOUND": sqlite3.InternalError,
    "SQLITE_ERROR": sqlite3.OperationalError,
    "SQLITE_PERM": sqlite3.OperationalError,
    "SQLITE_ABORT": sqlite3.OperationalError,
    "SQLITE_BUSY": sqlite3.OperationalError,
    "SQLITE_LOCKED": sqlite3.OperationalError,
    "SQLITE_READONLY": sqlite3.OperationalError,
    "SQLITE_INTERRUPT": sqlite3.OperationalError,
    "SQLITE_IOERR": sqlite3.OperationalError,
    "SQLITE_FULL": sqlite3.OperationalError,
    "SQLITE_CANTOPEN": sqlite3.OperationalError,
    "SQLITE_PROTOCOL": sqlite3.OperationalError,
    "SQLITE_EMPTY": sqlite3.OperationalError,
    "SQLITE_SCHEMA": sqlite3.OperationalError,
    "SQLITE_CORRUPT": sqlite3.DatabaseError,
    "SQLITE_NOTADB": sqlite3.DatabaseError,
    "SQLITE_TOOBIG": sqlite3.DataError,
    "SQLITE_CONSTRAINT": sqlite3.IntegrityError,
    "SQLITE_MISMATCH": sqlite3.IntegrityError,
    "SQLITE_MISUSE": sqlite3.InterfaceError,
    "SQLITE_RANGE": sqlite3.InterfaceError,
}

_SQLITE3_MESSAGES: dict[str, tuple[type[sqlite3.Error], str]] = {
    # sqlite3 refuses a second statement itself, before SQLite sees it; the same class and words here
    "SQL_MANY_STATEMENTS": (sqlite3.ProgrammingError, "You can only execute one statement at a time."),
}

_PROGRAMMING_ERRORS = frozenset({"ARGS_INVALID", "ARGS_BOTH_POSITIONAL_AND_NAMED"})

# Errors that are SQLite's SQLITE_ERROR, sent with libsql-server's own codes: SQLITE_UNKNOWN is what it sends for a
# SQLite error it doesn't classify (no such table, no transaction is active, ...); the two SQL_ codes come from its
# own parser and from SQLite's prepare step
_SQLITE_ERROR_CODES = frozenset({"SQLITE_UNKNOWN", "SQL_PARSE_ERROR", "SQL_INPUT_ERROR"})

_PREFIXES = ("SQLite error: ", "SQL input error: ", "SQL string could not be parsed: ")
_AT_OFFSET = re.compile(r" \(at offset \d+\)$")

# libsql-server's parser names a token by its type; SQLite quotes the text. Keywords are named by themselves.
_TOKEN_TEXT = {
    "LP": "(", "RP": ")", "COMMA": ",", "SEMI": ";", "DOT": ".", "EQ": "=", "NE": "!=", "LT": "<", "LE": "<=",
    "GT": ">", "GE": ">=", "PLUS": "+", "MINUS": "-", "STAR": "*", "SLASH": "/", "REM": "%", "CONCAT": "||",
    "PTR": "->", "BITAND": "&", "BITOR": "|", "BITNOT": "~", "LSHIFT": "<<", "RSHIFT": ">>",
}  # fmt: skip
_SYNTAX_AROUND = re.compile(r"^syntax error around L\d+:\d+: `(.*)`$", re.DOTALL)
_SYNTAX_NEAR = re.compile(r'^near (\w+), ".*": syntax error at \((\d+), (\d+)\)$', re.DOTALL)
_END_OF_INPUT = re.compile(r"^unexpected end of input at \(\d+, \d+\)$")
_BAD_TOKEN = re.compile(
    r"^(non-terminated literal|non-terminated bracket|malformed blob literal|bad variable name|malformed hex integer"
    r"|bad number|expected = sign) at \((\d+), (\d+)\)$"
)


def from_hrana(error: hrana.Error, *, http_status: int | None = None, sql: str | None = None) -> sqlite3.Error:
    """The exception for an error the server reported, of the class sqlite3 raises for it, with sqlite3's message.

    SQLite errors lose the server's prefixes ("SQLite error: ", "SQL input error: ... (at offset N)"), so `str(e)`
    reads as with sqlite3 ("UNIQUE constraint failed: t.x"), and carry `sqlite_errorcode` and `sqlite_errorname`.
    The server sends only primary codes: SQLITE_CONSTRAINT where SQLite says SQLITE_CONSTRAINT_UNIQUE.

    libsql-server parses SQL itself before SQLite does, and words its syntax errors its own way; the common ones
    are put back into SQLite's words (`near "SELEC": syntax error`, `incomplete input`, `unrecognized token: "'a"`),
    which takes the statement (`sql`) where the server gives only a position. The rest keep the server's words.
    """
    code = error.code or ""
    if code in _SQLITE3_MESSAGES:
        cls, message = _SQLITE3_MESSAGES[code]
        return annotate(cls(message), hrana_code=code, http_status=http_status)
    message = error.message
    for prefix in _PREFIXES:
        message = message.removeprefix(prefix)
    if code == "SQL_INPUT_ERROR":
        message = _AT_OFFSET.sub("", message)
    elif code == "SQL_PARSE_ERROR":
        message = _sqlite_syntax_error(message, sql)

    if code in _SQLITE_ERROR_CODES:
        sqlite_code = "SQLITE_ERROR"
    elif code.startswith("SQLITE_"):
        sqlite_code = code
    else:
        sqlite_code = None

    if code in _BY_HRANA_CODE:
        cls = _BY_HRANA_CODE[code]
    elif code in _PROGRAMMING_ERRORS:
        cls = sqlite3.ProgrammingError
    elif sqlite_code is not None:
        cls = _BY_SQLITE_CODE.get(sqlite_code, sqlite3.DatabaseError)  # CPython's default for other codes
    else:
        cls = sqlite3.OperationalError
    exc = annotate(cls(message), hrana_code=error.code, http_status=http_status)
    if sqlite_code is not None and isinstance(number := getattr(sqlite3, sqlite_code, None), int):
        exc.sqlite_errorcode = number  # sqlite3 has a constant for each primary code
        exc.sqlite_errorname = sqlite_code
    return exc


def _sqlite_syntax_error(message: str, sql: str | None) -> str:
    if match := _SYNTAX_AROUND.match(message):
        return f'near "{match[1]}": syntax error'
    if _END_OF_INPUT.match(message):
        return "incomplete input"
    if match := _SYNTAX_NEAR.match(message):
        text = _TOKEN_TEXT.get(match[1], match[1])
        if sql is not None:  # the position is just past the token: take it as written
            end = _offset(sql, int(match[2]), int(match[3]))
            written = sql[end - len(text) : end]
            if written.casefold() == text.casefold():
                text = written
        return f'near "{text}": syntax error'
    if (match := _BAD_TOKEN.match(message)) and sql is not None:
        start = _offset(sql, int(match[2]), int(match[3]))
        return f'unrecognized token: "{_bad_token(match[1], sql, start)}"'
    return message


def _bad_token(kind: str, sql: str, start: int) -> str:
    """The token SQLite reports as unrecognized, starting where the server's parser stopped."""
    if kind.startswith("non-terminated"):
        return sql[start:]  # an unclosed quote or bracket runs to the end
    if kind == "malformed blob literal":
        close = sql.find("'", start + 2)
        return sql[start:] if close < 0 else sql[start : close + 1]
    if kind in ("malformed hex integer", "bad number"):
        end = start
        while end < len(sql) and (sql[end].isalnum() or sql[end] in "._"):
            end += 1
        return sql[start:end]
    return sql[start : start + 1]  # a lone $, :, #, !


def _offset(sql: str, line: int, column: int) -> int:
    """A 1-based (line, column) as an index into `sql`."""
    lines = sql.split("\n")
    return sum(len(text) + 1 for text in lines[: line - 1]) + column - 1


def annotate[E: sqlite3.Error](exc: E, *, hrana_code: str | None = None, http_status: int | None = None) -> E:
    """Attach the server's error code and the HTTP status, for logs and for code that needs to tell them apart."""
    exc.hrana_code = hrana_code  # ty: ignore[missing-attribute]
    exc.http_status = http_status  # ty: ignore[missing-attribute]
    return exc
