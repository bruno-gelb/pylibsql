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


def from_hrana(error: hrana.Error, *, http_status: int | None = None) -> sqlite3.Error:
    """The exception for an error the server reported.

    #10 completes the mapping: SQLite codes as CPython maps them, and messages cleaned up to match sqlite3.
    """
    cls = _BY_HRANA_CODE.get(error.code or "", sqlite3.OperationalError)
    return annotate(cls(error.message), hrana_code=error.code, http_status=http_status)


def annotate[E: sqlite3.Error](exc: E, *, hrana_code: str | None = None, http_status: int | None = None) -> E:
    """Attach the server's error code and the HTTP status, for logs and for code that needs to tell them apart."""
    exc.hrana_code = hrana_code  # ty: ignore[missing-attribute]
    exc.http_status = http_status  # ty: ignore[missing-attribute]
    return exc
