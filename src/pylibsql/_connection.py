"""The DB-API connection to a libSQL server: like `sqlite3.Connection`, over one Hrana stream."""

import sqlite3
import threading
from collections.abc import Callable, Iterable
from types import TracebackType
from typing import Any, Literal, Self

from pylibsql import _errors as errors
from pylibsql import _hrana as hrana
from pylibsql._cursor import Cursor, Parameters, is_dml
from pylibsql._stream import Stream

type Autocommit = bool | int  # True, False or sqlite3.LEGACY_TRANSACTION_CONTROL

_ISOLATION_LEVELS = ("", "DEFERRED", "IMMEDIATE", "EXCLUSIVE")


def check_autocommit(value: object) -> Autocommit:
    if value is True or value is False:
        return value
    if type(value) is int and value == sqlite3.LEGACY_TRANSACTION_CONTROL:
        return sqlite3.LEGACY_TRANSACTION_CONTROL
    raise ValueError("autocommit must be True, False, or sqlite3.LEGACY_TRANSACTION_CONTROL")


def check_isolation_level(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("isolation_level must be str or None")
    if value.upper() not in _ISOLATION_LEVELS:
        raise ValueError("isolation_level string must be '', 'DEFERRED', 'IMMEDIATE', or 'EXCLUSIVE'")
    return value.upper()


class Connection:
    """A connection to a database on a libSQL server.

    Statements run on the server, on the connection's own stream (see `_stream.py`), so a transaction begun with
    `BEGIN IMMEDIATE` in one call is still open in the next.

    Transactions follow sqlite3 (Python 3.12+) in all three modes:

    - `autocommit=True`: SQL runs as written; `commit()` and `rollback()` do nothing.
    - `autocommit=False`: a transaction is always open; `commit()` and `rollback()` end it and open the next. The
      `BEGIN` is sent with the next statement rather than at once, so an idle connection holds no transaction on
      the server (which would expire with its stream); what the code sees is the same.
    - `autocommit=LEGACY_TRANSACTION_CONTROL` (the default): `BEGIN <isolation_level>` is sent before an INSERT,
      UPDATE, DELETE or REPLACE outside a transaction, and `commit()` ends it; `isolation_level=None` turns this off.
    """

    row_factory: Callable[[Any, tuple[Any, ...]], Any] | None
    text_factory: Callable[[bytes], Any]
    """Makes TEXT values from their UTF-8 bytes, as in sqlite3: `str` (the default), `bytes`, or any callable."""

    def __init__(
        self,
        stream: Stream,
        *,
        autocommit: Autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL,
        isolation_level: str | None = "",
        check_same_thread: bool = True,
    ) -> None:
        self._stream = stream
        self._check_same_thread = check_same_thread
        self._thread = threading.get_ident()
        self._autocommit = check_autocommit(autocommit)
        self._isolation_level = check_isolation_level(isolation_level)
        self._pending_begin = self._autocommit is False  # sqlite3 opens the transaction in connect()
        self.row_factory = None
        self.text_factory = str
        self._last_insert_rowid = 0  # SQLite's value on a new connection
        self._closed = False

    @property
    def autocommit(self) -> Autocommit:
        self._check_open()
        return self._autocommit

    @autocommit.setter
    def autocommit(self, value: Autocommit) -> None:
        """As in sqlite3: True commits an open transaction, False opens one, LEGACY_TRANSACTION_CONTROL leaves
        whatever is open as it is."""
        self._check_open()
        value = check_autocommit(value)
        if value is True:
            if self._stream.in_transaction:
                self._run_plain("COMMIT")
            self._pending_begin = False
        elif value is False:
            if not self.in_transaction:
                self._pending_begin = True
        elif self._pending_begin:
            self._run_plain("BEGIN")  # leaving False mode: its transaction is a real one from now on
            self._pending_begin = False
        self._autocommit = value

    @property
    def isolation_level(self) -> str | None:
        self._check_closed()
        return self._isolation_level

    @isolation_level.setter
    def isolation_level(self, value: str | None) -> None:
        """As in sqlite3: setting None commits an open transaction first."""
        self._check_open()
        level = check_isolation_level(value)
        if level is None:
            self.commit()
        self._isolation_level = level

    @property
    def in_transaction(self) -> bool:
        """Whether a transaction is open, as of the last statement."""
        self._check_closed()
        return self._stream.in_transaction or self._pending_begin

    def cursor(self, factory: Callable[[Connection], Cursor] = Cursor) -> Cursor:
        self._check_open()
        return factory(self)

    def execute(self, sql: str, parameters: Parameters = (), /) -> Cursor:
        return self.cursor().execute(sql, parameters)

    def commit(self) -> None:
        """Commit the open transaction. Nothing with `autocommit=True`, as in sqlite3: a transaction opened with an
        explicit BEGIN there ends with an explicit COMMIT. With `autocommit=False` the next one opens right after."""
        self._check_open()
        self._end("COMMIT")

    def rollback(self) -> None:
        """Roll back the open transaction. Nothing with `autocommit=True`; with `autocommit=False` the next
        transaction opens right after."""
        self._check_open()
        self._end("ROLLBACK")

    def close(self) -> None:
        """Close the connection without committing: an open transaction is rolled back (the server discards it
        with the stream)."""
        self._check_thread()
        if self._closed:
            return
        self._closed = True
        self._pending_begin = False
        self._stream.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None
    ) -> Literal[False]:
        """Like sqlite3: commit on success, roll back on an exception; nothing at all with `autocommit=True`. The
        connection stays open."""
        self._check_open()
        if self._autocommit is not True:
            if kind is None:
                self.commit()
            else:
                self.rollback()
        return False

    def executemany(self, sql: str, parameters: Iterable[Parameters], /) -> Cursor:
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql_script: str, /) -> Cursor:
        return self.cursor().executescript(sql_script)

    def _run_statement(self, sql: str, request: hrana.Json) -> hrana.StreamResult:
        """Run one statement, preceded by the BEGIN the transaction mode calls for, in the same round trip."""
        (result,) = self._run_with(self._begin_for(sql), [request])
        return result

    def _run_script(self, sql_script: str) -> list[hrana.StreamResult]:
        """Run a script as sqlite3's executescript() does: in legacy mode an open transaction is committed first;
        nothing else is added. The script's own statements decide the rest."""
        prefix: list[hrana.Json] = []
        if self._autocommit is False and self._pending_begin:
            prefix = [_execute("BEGIN")]  # the transaction autocommit=False keeps open
        elif self._autocommit == sqlite3.LEGACY_TRANSACTION_CONTROL and self._stream.in_transaction:
            prefix = [_execute("COMMIT")]
        return self._run_with(prefix, [hrana.sequence_request(sql_script), _query("SELECT last_insert_rowid()")])

    def _run_with(self, prefix: list[hrana.Json], requests: list[hrana.Json]) -> list[hrana.StreamResult]:
        """Run the requests after transaction control (`prefix`) in one round trip; raise if the prefix fails."""
        self._check_open()
        if not prefix and not requests:
            return []
        # a PRAGMA after our BEGIN runs inside a transaction: not a session setting to replay
        results = self._stream.run([*prefix, *requests], session=not prefix)
        for result in results[: len(prefix)]:
            if isinstance(result, hrana.Error):
                raise errors.from_hrana(result)
        if prefix:
            self._pending_begin = False
        return results[len(prefix) :]

    def _begin_for(self, sql: str) -> list[hrana.Json]:
        if self._stream.in_transaction or self._autocommit is True:
            return []
        if self._autocommit is False:
            return [_execute("BEGIN")] if self._pending_begin else []
        if self._isolation_level is not None and is_dml(sql):
            return [_execute(f"BEGIN {self._isolation_level}")]
        return []

    def _end(self, statement: Literal["COMMIT", "ROLLBACK"]) -> None:
        if self._autocommit is True:
            return
        if self._autocommit is False:
            # sqlite3 sends it unconditionally here: after an explicit COMMIT, commit() raises "no transaction is
            # active". A BEGIN not sent yet stands for an empty transaction, which ends without a round trip.
            if not self._pending_begin:
                self._run_plain(statement)
            self._pending_begin = True
        elif self._stream.in_transaction:
            self._run_plain(statement)

    def _run_plain(self, sql: str) -> None:
        """Run transaction control SQL as is, raising if it fails."""
        (result,) = self._stream.run([_execute(sql)])
        if isinstance(result, hrana.Error):
            raise errors.from_hrana(result)

    def _check_open(self) -> None:
        self._check_thread()
        self._check_closed()

    def _check_closed(self) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")

    def _check_thread(self) -> None:
        """sqlite3's `check_same_thread`: by default only the thread that opened a connection may use it."""
        if self._check_same_thread and (current := threading.get_ident()) != self._thread:
            raise sqlite3.ProgrammingError(
                "SQLite objects created in a thread can only be used in that same thread. The object was created "
                f"in thread id {self._thread} and this is thread id {current}."
            )


def _execute(sql: str) -> hrana.Json:
    return hrana.execute_request(hrana.stmt(sql, want_rows=False))


def _query(sql: str) -> hrana.Json:
    return hrana.execute_request(hrana.stmt(sql))
