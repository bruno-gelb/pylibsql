"""The DB-API connection to a libSQL server: like `sqlite3.Connection`, over one Hrana stream."""

import sqlite3
from collections.abc import Callable, Sequence
from types import TracebackType
from typing import Any, Literal, Self

from pylibsql import _hrana as hrana
from pylibsql._cursor import Cursor, Parameters
from pylibsql._stream import Stream

type Autocommit = bool | int  # True, False or sqlite3.LEGACY_TRANSACTION_CONTROL


class Connection:
    """A connection to a database on a libSQL server.

    Statements run on the server, on the connection's own stream (see `_stream.py`), so a transaction begun with
    `BEGIN IMMEDIATE` in one call is still open in the next.
    """

    row_factory: Callable[[Any, tuple[Any, ...]], Any] | None

    def __init__(
        self,
        stream: Stream,
        *,
        autocommit: Autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL,
        isolation_level: Literal["DEFERRED", "IMMEDIATE", "EXCLUSIVE"] | None = "DEFERRED",
    ) -> None:
        self._stream = stream
        self._autocommit = autocommit
        self._isolation_level = isolation_level
        self.row_factory = None
        self._last_insert_rowid = 0  # SQLite's value on a new connection
        self._closed = False

    @property
    def autocommit(self) -> Autocommit:
        return self._autocommit

    @property
    def isolation_level(self) -> str | None:
        return self._isolation_level

    @property
    def in_transaction(self) -> bool:
        """Whether a transaction is open on the server, as of the last statement."""
        self._check_open()
        return self._stream.in_transaction

    def cursor(self, factory: Callable[[Connection], Cursor] = Cursor) -> Cursor:
        self._check_open()
        return factory(self)

    def execute(self, sql: str, parameters: Parameters = (), /) -> Cursor:
        return self.cursor().execute(sql, parameters)

    def commit(self) -> None:
        """Commit the open transaction, if there is one. With `autocommit=True` it does nothing, as in sqlite3: a
        transaction opened with an explicit BEGIN ends with an explicit COMMIT."""
        self._check_open()
        if self._autocommit is not True and self._stream.in_transaction:
            self.execute("COMMIT")

    def rollback(self) -> None:
        """Roll back the open transaction, if there is one. With `autocommit=True` it does nothing, as in sqlite3."""
        self._check_open()
        if self._autocommit is not True and self._stream.in_transaction:
            self.execute("ROLLBACK")

    def close(self) -> None:
        """Close the connection; an open transaction is rolled back (the server discards it with the stream)."""
        if self._closed:
            return
        self._closed = True
        self._stream.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None
    ) -> Literal[False]:
        """Like sqlite3: commit on success, roll back on an exception; nothing at all with `autocommit=True`. The
        connection stays open."""
        if self._autocommit is not True:
            if kind is None:
                self.commit()
            else:
                self.rollback()
        return False

    def _run(self, requests: Sequence[hrana.Json]) -> list[hrana.StreamResult]:
        self._check_open()
        return self._stream.run(requests)

    def _check_open(self) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
