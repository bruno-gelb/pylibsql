"""The scaffold works: the package imports, and the test server speaks Hrana 3 over HTTP."""

import httpx

import pylibsql
from tests.conftest import empty_database, execute, pipeline


def test_version() -> None:
    assert pylibsql.__version__


def test_server_speaks_hrana_3(server_client: httpx.Client, server_url: str) -> None:
    assert server_client.get("/v3").status_code == 200
    (result,) = pipeline(server_client, execute("SELECT 1"))
    assert result["result"]["rows"] == [[{"type": "integer", "value": "1"}]]


def test_empty_database_drops_everything(server_client: httpx.Client, server_url: str) -> None:
    pipeline(
        server_client,
        execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)"),
        execute("CREATE TABLE child (parent_id REFERENCES parent (id))"),
        execute("INSERT INTO parent VALUES (1)"),
        execute("INSERT INTO child VALUES (1)"),
        execute("CREATE VIEW children AS SELECT * FROM child"),
        execute("CREATE TRIGGER no_delete BEFORE DELETE ON parent BEGIN SELECT RAISE(ABORT, 'no'); END"),
        execute("CREATE VIRTUAL TABLE search USING fts5 (body)"),
        execute("CREATE TABLE counted (id INTEGER PRIMARY KEY AUTOINCREMENT)"),
        execute("INSERT INTO counted DEFAULT VALUES"),
        execute("PRAGMA user_version = 7"),
    )

    empty_database(server_client)

    tables, sequences, version = pipeline(
        server_client,
        execute("SELECT name FROM sqlite_schema WHERE name != 'sqlite_sequence'"),
        execute("SELECT count(*) FROM sqlite_sequence"),
        execute("PRAGMA user_version"),
    )
    assert tables["result"]["rows"] == []
    assert sequences["result"]["rows"] == [[{"type": "integer", "value": "0"}]]
    assert version["result"]["rows"] == [[{"type": "integer", "value": "0"}]]
