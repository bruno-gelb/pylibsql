import math
import sqlite3

import pytest

from pylibsql import _hrana as hrana


@pytest.mark.parametrize(
    ("value", "wire"),
    [
        (None, {"type": "null"}),
        (0, {"type": "integer", "value": "0"}),
        (hrana.INT64_MAX, {"type": "integer", "value": "9223372036854775807"}),
        (hrana.INT64_MIN, {"type": "integer", "value": "-9223372036854775808"}),
        (True, {"type": "integer", "value": "1"}),
        (False, {"type": "integer", "value": "0"}),
        (2.5, {"type": "float", "value": 2.5}),
        (-0.0, {"type": "float", "value": -0.0}),
        ("", {"type": "text", "value": ""}),
        ("héllo ✓ \x00", {"type": "text", "value": "héllo ✓ \x00"}),
        (b"", {"type": "blob", "base64": ""}),
        (b"\x00\xff", {"type": "blob", "base64": "AP8="}),
        (bytearray(b"\xfb\xff"), {"type": "blob", "base64": "+/8="}),
        (memoryview(b"abc"), {"type": "blob", "base64": "YWJj"}),
    ],
)
def test_encode_value(value: object, wire: dict) -> None:
    assert hrana.encode_value(value) == wire


def test_encode_keeps_int_and_str_subclasses_plain() -> None:
    class Flag(int):
        pass

    class Name(str):
        pass

    assert hrana.encode_value(Flag(3)) == {"type": "integer", "value": "3"}
    encoded = hrana.encode_value(Name("x"))
    assert type(encoded["value"]) is str


@pytest.mark.parametrize("value", [hrana.INT64_MAX + 1, hrana.INT64_MIN - 1])
def test_encode_int_out_of_range(value: int) -> None:
    with pytest.raises(OverflowError, match="too large to convert to SQLite INTEGER"):
        hrana.encode_value(value)


def test_encode_nan_is_null_like_sqlite() -> None:
    assert hrana.encode_value(math.nan) == {"type": "null"}


@pytest.mark.parametrize("value", [math.inf, -math.inf])
def test_encode_infinity_is_refused(value: float) -> None:
    with pytest.raises(sqlite3.DataError, match="infinite floats"):
        hrana.encode_value(value)


def test_encode_lone_surrogate_fails_like_sqlite() -> None:
    with pytest.raises(UnicodeEncodeError):
        hrana.encode_value("\ud800")


def test_encode_unsupported_type() -> None:
    with pytest.raises(TypeError, match="type 'dict' is not supported"):
        hrana.encode_value({})


@pytest.mark.parametrize(
    ("wire", "value"),
    [
        ({"type": "null"}, None),
        ({"type": "integer", "value": "-9223372036854775808"}, hrana.INT64_MIN),
        ({"type": "integer", "value": 7}, 7),
        ({"type": "float", "value": 0.1}, 0.1),
        ({"type": "float", "value": 5}, 5.0),
        ({"type": "text", "value": "ok"}, "ok"),
        ({"type": "blob", "base64": "AP8"}, b"\x00\xff"),
        ({"type": "blob", "base64": "AP8="}, b"\x00\xff"),
        ({"type": "blob", "base64": "YWJj"}, b"abc"),
        ({"type": "blob", "base64": ""}, b""),
    ],
)
def test_decode_value(wire: dict, value: object) -> None:
    decoded = hrana.decode_value(wire)
    assert decoded == value
    assert type(decoded) is type(value)


def test_decode_infinite_float_is_refused() -> None:
    with pytest.raises(sqlite3.DataError, match="infinite floats"):
        hrana.decode_value({"type": "float", "value": None})


def test_decode_unknown_type() -> None:
    with pytest.raises(sqlite3.InterfaceError, match="unknown Hrana value type"):
        hrana.decode_value({"type": "decimal", "value": "1"})


@pytest.mark.parametrize("value", [None, 1, -(2**63), 1.5, "text", b"\x00\x01\xfe\xff" * 100])
def test_round_trip(value: object) -> None:
    assert hrana.decode_value(hrana.encode_value(value)) == value


def test_stmt() -> None:
    assert hrana.stmt("SELECT 1") == {"sql": "SELECT 1", "want_rows": True}
    one = hrana.encode_value(1)
    assert hrana.stmt("SELECT ?", [one], want_rows=False) == {"sql": "SELECT ?", "want_rows": False, "args": [one]}
    assert hrana.stmt("SELECT :a", named_args={":a": one}) == {
        "sql": "SELECT :a",
        "want_rows": True,
        "named_args": [{"name": ":a", "value": one}],
    }


def test_batch_with_conditions() -> None:
    first = hrana.step(hrana.stmt("BEGIN"))
    second = hrana.step(hrana.stmt("INSERT INTO t VALUES (1)"), hrana.ok(0))
    third = hrana.step(
        hrana.stmt("ROLLBACK"), hrana.and_(hrana.not_(hrana.is_autocommit()), hrana.or_(hrana.error(1), hrana.ok(1)))
    )
    assert hrana.batch_request([first, second, third]) == {
        "type": "batch",
        "batch": {
            "steps": [
                {"stmt": {"sql": "BEGIN", "want_rows": True}, "condition": None},
                {
                    "stmt": {"sql": "INSERT INTO t VALUES (1)", "want_rows": True},
                    "condition": {"type": "ok", "step": 0},
                },
                {
                    "stmt": {"sql": "ROLLBACK", "want_rows": True},
                    "condition": {
                        "type": "and",
                        "conds": [
                            {"type": "not", "cond": {"type": "is_autocommit"}},
                            {"type": "or", "conds": [{"type": "error", "step": 1}, {"type": "ok", "step": 1}]},
                        ],
                    },
                },
            ]
        },
    }


def test_decode_stmt_result() -> None:
    result = hrana.StmtResult.decode(
        {
            "cols": [{"name": "id", "decltype": "INTEGER"}, {"name": "data", "decltype": None}],
            "rows": [[{"type": "integer", "value": "1"}, {"type": "blob", "base64": "AP8"}]],
            "affected_row_count": 1,
            "last_insert_rowid": "42",
            "rows_read": 1,
            "rows_written": 1,
            "query_duration_ms": 0.1,
        }
    )
    assert result.columns == (hrana.Column("id", "INTEGER"), hrana.Column("data", None))
    assert result.rows == [(1, b"\x00\xff")]
    assert result.affected_row_count == 1
    assert result.last_insert_rowid == 42


def test_decode_stmt_result_without_rowid() -> None:
    result = hrana.StmtResult.decode({"cols": [], "rows": [], "affected_row_count": 0, "last_insert_rowid": None})
    assert result.last_insert_rowid is None
    assert result.rows == []


def test_decode_batch_result() -> None:
    result = hrana.BatchResult.decode(
        {
            "step_results": [{"cols": [], "rows": [], "affected_row_count": 1, "last_insert_rowid": "1"}, None, None],
            "step_errors": [None, {"message": "SQLite error: boom", "code": "SQLITE_ERROR"}, None],
        }
    )
    assert result.step_results[0] is not None and result.step_results[0].affected_row_count == 1
    assert result.step_results[1:] == [None, None]
    assert result.step_errors == [None, hrana.Error("SQLite error: boom", "SQLITE_ERROR"), None]


def test_decode_pipeline_response() -> None:
    response = hrana.PipelineResponse.decode(
        {
            "baton": "b1",
            "base_url": None,
            "results": [
                {"type": "ok", "response": {"type": "get_autocommit", "is_autocommit": True}},
                {"type": "error", "error": {"message": "no", "code": None}},
            ],
        }
    )
    assert response.baton == "b1"
    assert response.base_url is None
    assert response.results == [{"type": "get_autocommit", "is_autocommit": True}, hrana.Error("no", None)]


def test_decode_pipeline_response_unknown_result() -> None:
    with pytest.raises(sqlite3.InterfaceError):
        hrana.PipelineResponse.decode({"baton": None, "base_url": None, "results": [{"type": "maybe"}]})


def test_requests() -> None:
    assert hrana.execute_request(hrana.stmt("SELECT 1"))["type"] == "execute"
    assert hrana.sequence_request("SELECT 1; SELECT 2") == {"type": "sequence", "sql": "SELECT 1; SELECT 2"}
    assert hrana.get_autocommit_request() == {"type": "get_autocommit"}
    assert hrana.close_request() == {"type": "close"}
    assert hrana.pipeline_body(None, [hrana.close_request()]) == {"baton": None, "requests": [{"type": "close"}]}
