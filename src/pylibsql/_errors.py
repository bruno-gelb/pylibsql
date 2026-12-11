"""Exceptions: stdlib sqlite3's own classes, plus a few OperationalError subclasses only a server can raise.

pylibsql raises sqlite3's exception classes (`pylibsql.IntegrityError is sqlite3.IntegrityError`), so `except
sqlite3.IntegrityError` keeps working when the database moves to a server.
"""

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

_SQLITE_PREFIX = "SQLite error: "


def from_hrana(error: hrana.Error, *, http_status: int | None = None) -> sqlite3.Error:
    """The exception for an error the server reported, of the class sqlite3 raises for it.

    SQLite errors keep SQLite's message, without the server's "SQLite error: " prefix, so `str(e)` reads as it does
    with sqlite3 ("UNIQUE constraint failed: t.x"). Other server errors (libsql-server's own codes, or a code it
    sends for an error it couldn't classify, SQLITE_UNKNOWN) are OperationalError with the server's message.
    """
    code = error.code or ""
    if code in _SQLITE3_MESSAGES:
        cls, message = _SQLITE3_MESSAGES[code]
        return annotate(cls(message), hrana_code=code, http_status=http_status)
    message = error.message.removeprefix(_SQLITE_PREFIX)
    cls = _BY_HRANA_CODE.get(code) or _BY_SQLITE_CODE.get(code) or sqlite3.OperationalError
    return annotate(cls(message), hrana_code=error.code, http_status=http_status)


def annotate[E: sqlite3.Error](exc: E, *, hrana_code: str | None = None, http_status: int | None = None) -> E:
    """Attach the server's error code and the HTTP status, for logs and for code that needs to tell them apart."""
    exc.hrana_code = hrana_code  # ty: ignore[missing-attribute]
    exc.http_status = http_status  # ty: ignore[missing-attribute]
    return exc
