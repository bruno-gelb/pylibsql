"""The DB-API cursor of a remote connection: runs statements on the connection's stream and hands out their rows."""

import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from pylibsql import _errors as errors
from pylibsql import _hrana as hrana

if TYPE_CHECKING:
    from pylibsql._connection import Connection

type Description = tuple[tuple[str, None, None, None, None, None, None], ...]
type Parameters = Sequence[object] | Mapping[str, object]

_DML_KEYWORDS = ("insert", "update", "delete", "replace")


class Cursor:
    """Like `sqlite3.Cursor`. Results are fetched whole when the statement runs, then handed out from memory."""

    arraysize: int
    row_factory: Callable[[Any, tuple[Any, ...]], Any] | None

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self.arraysize = 1
        self.row_factory = connection.row_factory
        self._description: Description | None = None
        self._rowcount = -1
        self._lastrowid: int | None = None
        self._rows: list[tuple[hrana.Value, ...]] = []
        self._position = 0
        self._closed = False

    @property
    def connection(self) -> Connection:
        return self._connection

    @property
    def description(self) -> Description | None:
        """One 7-tuple per column of the last statement (only the name is set), or None if it returned no columns."""
        return self._description

    @property
    def rowcount(self) -> int:
        """Rows changed by the last INSERT, UPDATE, DELETE or REPLACE; -1 for any other statement, as in sqlite3."""
        return self._rowcount

    @property
    def lastrowid(self) -> int | None:
        """The connection's last inserted rowid after the last statement (None before the first one)."""
        return self._lastrowid

    def execute(self, sql: str, parameters: Parameters = (), /) -> Cursor:
        self._check_open()
        if not isinstance(sql, str):
            raise TypeError(f"execute() argument 1 must be str, not {type(sql).__name__}")
        args, named_args = _bind(parameters)
        statement = hrana.stmt(sql, args, named_args)
        result = self._connection._run_statement(sql, hrana.execute_request(statement))
        self._reset()

        if isinstance(result, hrana.Error):
            if result.code == "SQL_NO_STATEMENT":  # empty, or only comments: a no-op, as in sqlite3
                self._lastrowid = self._connection._last_insert_rowid
                return self
            raise errors.from_hrana(result)

        decoded = hrana.StmtResult.decode(result["result"])
        if decoded.columns:
            self._description = tuple((col.name or "", None, None, None, None, None, None) for col in decoded.columns)
        self._rows = decoded.rows
        if is_dml(sql):
            self._rowcount = decoded.affected_row_count
        if decoded.last_insert_rowid is not None:
            self._connection._last_insert_rowid = decoded.last_insert_rowid
        self._lastrowid = self._connection._last_insert_rowid
        return self

    def fetchone(self) -> Any:
        self._check_open()
        if self._position >= len(self._rows):
            return None
        row = self._rows[self._position]
        self._position += 1
        return self._make_row(row)

    def fetchmany(self, size: int | None = None) -> list[Any]:
        self._check_open()
        count = self.arraysize if size is None else size
        end = min(self._position + max(count, 0), len(self._rows))
        rows = self._rows[self._position : end]
        self._position = end
        return [self._make_row(row) for row in rows]

    def fetchall(self) -> list[Any]:
        self._check_open()
        rows = self._rows[self._position :]
        self._position = len(self._rows)
        return [self._make_row(row) for row in rows]

    def __iter__(self) -> Iterator[Any]:
        return self

    def __next__(self) -> Any:
        self._check_open()
        if self._position >= len(self._rows):
            raise StopIteration
        return self.fetchone()

    def close(self) -> None:
        self._closed = True
        self._rows = []

    def setinputsizes(self, sizes: object, /) -> None:
        """Required by DB-API; does nothing, as in sqlite3."""

    def setoutputsize(self, size: object, column: object = None, /) -> None:
        """Required by DB-API; does nothing, as in sqlite3."""

    def _make_row(self, row: tuple[hrana.Value, ...]) -> Any:
        factory = self.row_factory
        return row if factory is None else factory(self, row)

    def _reset(self) -> None:
        self._description = None
        self._rowcount = -1
        self._rows = []
        self._position = 0

    def _check_open(self) -> None:
        self._connection._check_open()
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor.")


def _bind(parameters: Parameters) -> tuple[list[hrana.Json], dict[str, hrana.Json] | None]:
    """Positional parameters as Hrana args, or named ones (a mapping) as named args."""
    if isinstance(parameters, Mapping):
        return [], {name: hrana.encode_value(value) for name, value in parameters.items()}
    return [hrana.encode_value(value) for value in parameters], None


def is_dml(sql: str) -> bool:
    """Whether sqlite3 counts `rowcount` for this statement: it starts, after whitespace and comments, with INSERT,
    UPDATE, DELETE or REPLACE (so `WITH ... INSERT` does not count, exactly as in CPython)."""
    rest = _skip_whitespace_and_comments(sql)
    return rest[:7].lower().startswith(_DML_KEYWORDS)


def _skip_whitespace_and_comments(sql: str) -> str:
    position = 0
    length = len(sql)
    while position < length:
        if sql[position].isspace():
            position += 1
        elif sql.startswith("--", position):
            newline = sql.find("\n", position)
            if newline == -1:
                return ""
            position = newline + 1
        elif sql.startswith("/*", position):
            end = sql.find("*/", position + 2)
            if end == -1:
                return ""
            position = end + 2
        else:
            break
    return sql[position:]
