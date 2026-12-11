"""The codec against a real libsql-server: what we encode, the server stores; what it sends, we decode."""

import httpx
import pytest

from pylibsql import _hrana as hrana

VALUES = [
    None,
    0,
    hrana.INT64_MAX,
    hrana.INT64_MIN,
    1.5,
    -0.0,
    1e308,
    "",
    "héllo ✓ 𝄞",
    b"",
    b"\x00\xff",
    bytes(range(256)) * 4,
]


def run(client: httpx.Client, *requests: hrana.Json) -> list[hrana.StreamResult]:
    body = hrana.pipeline_body(None, [*requests, hrana.close_request()])
    response = hrana.PipelineResponse.decode(client.post("/v3/pipeline", json=body).raise_for_status().json())
    return response.results[:-1]


@pytest.mark.parametrize("value", VALUES, ids=repr)
def test_values_round_trip_through_the_server(server_client: httpx.Client, server_url: str, value: object) -> None:
    statement = hrana.stmt("SELECT ?, typeof(?)", [hrana.encode_value(value)] * 2)
    (response,) = run(server_client, hrana.execute_request(statement))
    assert not isinstance(response, hrana.Error), response
    result = hrana.StmtResult.decode(response["result"])
    ((got, kind),) = result.rows
    assert got == value
    assert type(got) is type(value)
    kinds: dict[type, str] = {type(None): "null", int: "integer", float: "real", str: "text", bytes: "blob"}
    assert kind == kinds[type(value)]


def test_stored_values_come_back(server_client: httpx.Client, server_url: str) -> None:
    insert = hrana.stmt("INSERT INTO t (v) VALUES (?)", [hrana.encode_value(b"\x00\xff")])
    _, inserted, selected = run(
        server_client,
        hrana.execute_request(hrana.stmt("CREATE TABLE t (id INTEGER PRIMARY KEY, v BLOB)")),
        hrana.execute_request(insert),
        hrana.execute_request(hrana.stmt("SELECT id, v FROM t")),
    )
    assert not isinstance(inserted, hrana.Error) and not isinstance(selected, hrana.Error)
    assert hrana.StmtResult.decode(inserted["result"]).last_insert_rowid == 1
    assert hrana.StmtResult.decode(inserted["result"]).affected_row_count == 1
    result = hrana.StmtResult.decode(selected["result"])
    assert result.columns == (hrana.Column("id", "INTEGER"), hrana.Column("v", "BLOB"))
    assert result.rows == [(1, b"\x00\xff")]


def test_named_args_with_every_prefix(server_client: httpx.Client, server_url: str) -> None:
    one, two, three = (hrana.encode_value(n) for n in (1, 2, 3))
    statement = hrana.stmt("SELECT :a, @b, $c, :a", named_args={":a": one, "@b": two, "$c": three})
    (response,) = run(server_client, hrana.execute_request(statement))
    assert not isinstance(response, hrana.Error), response
    assert hrana.StmtResult.decode(response["result"]).rows == [(1, 2, 3, 1)]


def test_batch_skips_steps_after_a_failure(server_client: httpx.Client, server_url: str) -> None:
    steps = [
        hrana.step(hrana.stmt("CREATE TABLE t (x UNIQUE)")),
        hrana.step(hrana.stmt("INSERT INTO t VALUES (1)"), hrana.ok(0)),
        hrana.step(hrana.stmt("INSERT INTO t VALUES (1)"), hrana.ok(1)),
        hrana.step(hrana.stmt("INSERT INTO t VALUES (2)"), hrana.ok(2)),
    ]
    (response,) = run(server_client, hrana.batch_request(steps))
    assert not isinstance(response, hrana.Error), response
    result = hrana.BatchResult.decode(response["result"])
    assert [r is not None for r in result.step_results] == [True, True, False, False]
    assert result.step_errors[2] is not None and result.step_errors[2].code == "SQLITE_CONSTRAINT"
    assert result.step_errors[3] is None


def test_errors_and_autocommit(server_client: httpx.Client, server_url: str) -> None:
    failed, begun, in_tx, rolled_back, after = run(
        server_client,
        hrana.execute_request(hrana.stmt("SELEC 1")),
        hrana.execute_request(hrana.stmt("BEGIN")),
        hrana.get_autocommit_request(),
        hrana.execute_request(hrana.stmt("ROLLBACK")),
        hrana.get_autocommit_request(),
    )
    assert isinstance(failed, hrana.Error) and failed.code == "SQL_PARSE_ERROR"
    assert not isinstance(begun, hrana.Error) and not isinstance(rolled_back, hrana.Error)
    assert in_tx == {"type": "get_autocommit", "is_autocommit": False}
    assert after == {"type": "get_autocommit", "is_autocommit": True}


def test_sequence(server_client: httpx.Client, server_url: str) -> None:
    sequence, count = run(
        server_client,
        hrana.sequence_request("CREATE TABLE t (x); INSERT INTO t VALUES (1); INSERT INTO t VALUES (2);"),
        hrana.execute_request(hrana.stmt("SELECT count(*) FROM t")),
    )
    assert sequence == {"type": "sequence"}
    assert not isinstance(count, hrana.Error)
    assert hrana.StmtResult.decode(count["result"]).rows == [(2,)]
