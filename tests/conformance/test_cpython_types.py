"""Ported from CPython's Lib/test/test_sqlite3/test_types.py (Python Software Foundation License), to run on every
backend.

Left out: converters and `detect_types` (DeclTypesTests and ColNamesTests rely on them, BinaryConverterTests and
DateTimeTests too; not in 0.1.0), the module-level `sqlite3.adapt()` tests (stdlib's own function, not a
connection's), and the 2 GiB string and blob tests, which need more memory than CI has.
"""

import sqlite3
from collections.abc import Callable, Iterator

import pytest

from pylibsql import AnyConnection

type Connect = Callable[..., AnyConnection]


# --- SqliteTypeTests -------------------------------------------------------------------------------------------------


@pytest.fixture
def cur(connect: Connect) -> Iterator[sqlite3.Cursor]:
    con = connect()
    cur = con.cursor()
    cur.execute("create table test(i integer, s varchar, f number, b blob)")
    yield cur  # ty: ignore[invalid-yield]
    cur.close()


@pytest.mark.parametrize(
    ("column", "value", "expected"),
    [
        ("s", "Österreich", "Österreich"),
        ("s", "a\0b", "a\0b"),
        ("i", 42, 42),
        ("i", 123456789123456789, 123456789123456789),
        ("f", 3.14, 3.14),
        ("b", memoryview(b"Guglhupf"), b"Guglhupf"),
    ],
    ids=["string", "string_with_null_character", "small_int", "large_int", "float", "blob"],
)
def test_round_trip(cur: sqlite3.Cursor, column: str, value: object, expected: object) -> None:
    cur.execute(f"insert into test({column}) values (?)", (value,))  # noqa: S608 (constants)
    cur.execute(f"select {column} from test")  # noqa: S608 (constants)
    assert cur.fetchone()[0] == expected


def test_unicode_execute(cur: sqlite3.Cursor) -> None:
    cur.execute("select 'Österreich'")
    assert cur.fetchone()[0] == "Österreich"


def test_too_large_int(cur: sqlite3.Cursor) -> None:
    for value in (2**63, -(2**63) - 1, 2**64):
        with pytest.raises(OverflowError):
            cur.execute("insert into test(i) values (?)", (value,))
    cur.execute("select i from test")
    assert cur.fetchone() is None


def test_string_with_surrogates(cur: sqlite3.Cursor) -> None:
    for value in (0xD8FF, 0xDCFF):
        with pytest.raises(UnicodeEncodeError):
            cur.execute("insert into test(s) values (?)", (chr(value),))
    cur.execute("select s from test")
    assert cur.fetchone() is None


# --- the parts of DeclTypesTests that need no converter --------------------------------------------------------------


class Foo:
    def __init__(self, val: str) -> None:
        self.val = val

    def __conform__(self, protocol: object) -> str | None:
        return self.val if protocol is sqlite3.PrepareProtocol else None


class BadConform:
    def __init__(self, exc: type[BaseException]) -> None:
        self.exc = exc

    def __conform__(self, protocol: object) -> None:
        raise self.exc


def test_foo(cur: sqlite3.Cursor) -> None:
    cur.execute("insert into test(s) values (?)", (Foo("bla"),))
    assert cur.execute("select s from test").fetchone() == ("bla",)


def test_error_in_conform(cur: sqlite3.Cursor) -> None:
    with pytest.raises(sqlite3.ProgrammingError):
        cur.execute("insert into test(s) values (?)", (BadConform(TypeError),))
    with pytest.raises(sqlite3.ProgrammingError):
        cur.execute("insert into test(s) values (:val)", {"val": BadConform(TypeError)})
    with pytest.raises(KeyboardInterrupt):
        cur.execute("insert into test(s) values (?)", (BadConform(KeyboardInterrupt),))
    with pytest.raises(KeyboardInterrupt):
        cur.execute("insert into test(s) values (:val)", {"val": BadConform(KeyboardInterrupt)})


def test_unsupported_seq_and_dict(cur: sqlite3.Cursor) -> None:
    class Bar:
        pass

    with pytest.raises(sqlite3.ProgrammingError):
        cur.execute("insert into test(f) values (?)", (Bar(),))
    with pytest.raises(sqlite3.ProgrammingError):
        cur.execute("insert into test(f) values (:val)", {"val": Bar()})


def test_zero_sized_blob(cur: sqlite3.Cursor) -> None:
    cur.execute("insert into test(b) values (?)", (b"",))
    assert cur.execute("select b from test").fetchone() == (b"",)


# --- ColNamesTests without converters, and CommonTableExpressionTests ------------------------------------------------


def test_cursor_description_no_row(cur: sqlite3.Cursor) -> None:
    cur.execute("select * from test where 0 = 1")
    assert cur.description is not None
    assert [column[0] for column in cur.description] == ["i", "s", "f", "b"]


def test_cursor_description_insert(cur: sqlite3.Cursor) -> None:
    cur.execute("insert into test(i) values (1)")
    assert cur.description is None


def test_col_name_keeps_brackets_without_parse_colnames(cur: sqlite3.Cursor) -> None:
    cur.execute('select 1 as "x y [bar]"')
    assert cur.description is not None
    assert cur.description[0][0] == "x y [bar]"


def test_cursor_description_cte_simple(cur: sqlite3.Cursor) -> None:
    cur.execute("with one as (select 1) select * from one")
    assert cur.description is not None
    assert cur.description[0][0] == "1"


def test_cursor_description_cte_multiple_columns(cur: sqlite3.Cursor) -> None:
    cur.execute("insert into test(i) values(1)")
    cur.execute("insert into test(i) values(2)")
    cur.execute("with testCTE as (select * from test) select * from testCTE")
    assert cur.description is not None
    assert cur.description[0][0] == "i"


def test_cursor_description_cte(cur: sqlite3.Cursor) -> None:
    cur.execute("insert into test(i) values (1)")
    for value in (1, 2):
        cur.execute(f"with bar as (select * from test) select * from test where i = {value}")  # noqa: S608
        assert cur.description is not None
        assert cur.description[0][0] == "i"


# --- ObjectAdaptationTests: a registered adapter for int -------------------------------------------------------------


@pytest.fixture
def int_as_float() -> Iterator[None]:
    sqlite3.register_adapter(int, float)
    yield
    del sqlite3.adapters[(int, sqlite3.PrepareProtocol)]


@pytest.mark.usefixtures("int_as_float")
def test_caster_is_used(cur: sqlite3.Cursor) -> None:
    cur.execute("select ?", (4,))
    assert type(cur.fetchone()[0]) is float
