"""The SQL features applications rely on give the same results through the server as through sqlite3."""

import sqlite3

import pytest

from pylibsql import AnyConnection


def rows(db: AnyConnection, sql: str, parameters: tuple = ()) -> list[tuple]:
    return [tuple(row) for row in db.execute(sql, parameters).fetchall()]


def test_fts5_trigram(db: AnyConnection) -> None:
    db.execute("CREATE VIRTUAL TABLE f USING fts5(body, tokenize='trigram')")
    db.executemany("INSERT INTO f VALUES (?)", [("hello world",), ("yellow fellow",), ("nothing",)])
    assert rows(db, "SELECT body FROM f WHERE f MATCH ? ORDER BY rowid", ("ell",)) == [
        ("hello world",),
        ("yellow fellow",),
    ]
    assert rows(db, "SELECT body FROM f WHERE body LIKE '%llo%' ORDER BY rowid") == [
        ("hello world",),
        ("yellow fellow",),
    ]
    assert rows(db, "SELECT highlight(f, 0, '[', ']') FROM f WHERE f MATCH 'wor'") == [("hello [wor]ld",)]
    assert rows(db, "SELECT count(*) FROM f WHERE f MATCH 'zzz'") == [(0,)]


def test_json(db: AnyConnection) -> None:
    db.execute("CREATE TABLE j (doc)")
    db.execute("INSERT INTO j VALUES (?)", ('{"a": {"b": [1, 2]}, "s": "x"}',))
    assert rows(db, "SELECT doc ->> '$.s', doc -> '$.a', doc ->> '$.a.b[1]', json_extract(doc, '$.a.b') FROM j") == [
        ("x", '{"b":[1,2]}', 2, "[1,2]")
    ]
    assert rows(db, "SELECT key, value FROM j, json_each(j.doc, '$.a.b')") == [(0, 1), (1, 2)]
    assert rows(db, "SELECT json_group_array(value) FROM j, json_each(j.doc, '$.a.b')") == [("[1,2]",)]
    assert rows(db, "SELECT json(jsonb('[1, 2]'))") == [("[1,2]",)]
    assert rows(db, "SELECT json_object('k', ?)", (None,)) == [('{"k":null}',)]


def test_generated_columns(db: AnyConnection) -> None:
    db.execute("CREATE TABLE g (a INT, b INT GENERATED ALWAYS AS (a * 2) STORED, c INT AS (a + 1) VIRTUAL)")
    db.execute("INSERT INTO g (a) VALUES (3)")
    assert rows(db, "SELECT * FROM g") == [(3, 6, 4)]
    assert rows(db, "PRAGMA table_info(g)") == [(0, "a", "INT", 0, None, 0)]
    assert [row[-1] for row in rows(db, "PRAGMA table_xinfo(g)")] == [0, 3, 2]  # hidden: stored 3, virtual 2
    with pytest.raises(sqlite3.OperationalError, match="cannot INSERT into generated column"):
        db.execute("INSERT INTO g (a, b) VALUES (1, 2)")


def test_upsert_and_returning(db: AnyConnection) -> None:
    db.execute("CREATE TABLE u (k PRIMARY KEY, v, n DEFAULT 0)")
    db.execute("INSERT INTO u VALUES ('a', 1, 0)")
    sql = (
        "INSERT INTO u (k, v) VALUES (?, ?), (?, ?) "
        "ON CONFLICT (k) DO UPDATE SET v = excluded.v, n = n + 1 RETURNING k, v, n"
    )
    assert rows(db, sql, ("a", 2, "b", 3)) == [("a", 2, 1), ("b", 3, 0)]
    assert rows(db, "INSERT INTO u (k, v) VALUES ('a', 9) ON CONFLICT DO NOTHING RETURNING k") == []
    assert rows(db, "UPDATE u SET v = v * 10 WHERE k = 'b' RETURNING *") == [("b", 30, 0)]
    cursor = db.execute("DELETE FROM u WHERE k = 'a' RETURNING k, v")
    assert cursor.fetchall() == [("a", 2)]
    assert cursor.rowcount == 1
    assert rows(db, "INSERT OR REPLACE INTO u (k, v) VALUES ('b', 0) RETURNING n") == [(0,)]


def test_with_recursive(db: AnyConnection) -> None:
    sql = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?) SELECT group_concat(i) FROM n"
    assert rows(db, sql, (5,)) == [("1,2,3,4,5",)]


def test_schema_pragmas(db: AnyConnection) -> None:
    assert rows(db, "PRAGMA user_version") == [(0,)]
    db.execute("PRAGMA user_version = 7")
    assert rows(db, "PRAGMA user_version") == [(7,)]
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT 'x')")
    db.execute("CREATE TABLE c (id INTEGER PRIMARY KEY, p INTEGER REFERENCES p (id))")
    db.execute("CREATE INDEX c_p ON c (p) WHERE p > 0")
    assert rows(db, "PRAGMA table_info(p)") == [
        (0, "id", "INTEGER", 0, None, 1),
        (1, "name", "TEXT", 1, "'x'", 0),
    ]
    assert rows(db, "SELECT name FROM pragma_table_info('c') ORDER BY cid") == [("id",), ("p",)]
    assert rows(db, "PRAGMA index_list(c)") == [(0, "c_p", 0, "c", 1)]
    assert rows(db, "PRAGMA foreign_key_list(c)") == [(0, 0, "p", "p", "id", "NO ACTION", "NO ACTION", "NONE")]
    db.execute("PRAGMA foreign_keys = OFF")
    db.execute("INSERT INTO c VALUES (1, 42)")
    assert rows(db, "PRAGMA foreign_key_check") == [("c", 1, "p", 0)]
    assert rows(db, "PRAGMA integrity_check") == [("ok",)]
    assert rows(db, "PRAGMA quick_check") == [("ok",)]
    assert rows(db, "PRAGMA encoding") == [("UTF-8",)]


def test_savepoints(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    db.commit()
    db.isolation_level = None
    db.execute("BEGIN")
    db.execute("INSERT INTO t VALUES (1)")
    db.execute("SAVEPOINT a")
    db.execute("INSERT INTO t VALUES (2)")
    db.execute("ROLLBACK TO a")
    db.execute("RELEASE a")
    db.execute("COMMIT")
    assert rows(db, "SELECT x FROM t") == [(1,)]
    db.execute("SAVEPOINT outside")  # outside a transaction, a savepoint begins one
    assert db.in_transaction
    db.execute("RELEASE outside")
    assert not db.in_transaction


def test_triggers_views_and_alter_table(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (k PRIMARY KEY, n DEFAULT 0)")
    db.execute("CREATE TRIGGER tr AFTER INSERT ON t BEGIN UPDATE t SET n = 99 WHERE k = new.k; END")
    db.execute("CREATE VIEW v AS SELECT k, n FROM t")
    db.execute("INSERT INTO t (k) VALUES ('a')")
    assert rows(db, "SELECT * FROM v") == [("a", 99)]
    db.execute("ALTER TABLE t ADD COLUMN z TEXT DEFAULT 'zz'")
    db.execute("ALTER TABLE t RENAME COLUMN z TO zed")
    assert rows(db, "SELECT zed FROM t") == [("zz",)]
    db.execute("ALTER TABLE t DROP COLUMN zed")
    db.execute("DROP VIEW v")
    db.execute("ALTER TABLE t RENAME TO t2")
    assert rows(db, "SELECT name FROM sqlite_schema WHERE type = 'table' AND name = 't2'") == [("t2",)]


def test_strict_tables_and_autoincrement(db: AnyConnection) -> None:
    db.execute("CREATE TABLE s (i INTEGER, t TEXT) STRICT")
    with pytest.raises(sqlite3.IntegrityError, match=r"cannot store TEXT value in INTEGER column s\.i"):
        db.execute("INSERT INTO s VALUES ('x', 'y')")
    db.execute("CREATE TABLE ai (id INTEGER PRIMARY KEY AUTOINCREMENT, x)")
    cursor = db.execute("INSERT INTO ai (x) VALUES (1)")
    assert cursor.lastrowid == 1
    assert rows(db, "SELECT seq FROM sqlite_sequence WHERE name = 'ai'") == [(1,)]


def test_functions(db: AnyConnection) -> None:
    assert rows(db, "SELECT sqrt(16), pow(2, 10), ln(1)") == [(4.0, 1024.0, 0.0)]
    assert rows(db, "SELECT date('2026-12-11', '+1 day'), unixepoch('2026-01-01')") == [("2026-12-12", 1767225600)]
    assert rows(db, "SELECT 'A' = 'a' COLLATE NOCASE, upper('é'), lower('ÀB')") == [(1, "é", "Àb")]
    assert rows(db, "SELECT printf('%5.2f', 3.14159), format('%d', 5), iif(1, 'y', 'n'), unhex('41')") == [
        (" 3.14", "5", "y", b"A")
    ]
    assert rows(db, "SELECT typeof(1), typeof(1.0), typeof('a'), typeof(x'00'), typeof(NULL)") == [
        ("integer", "real", "text", "blob", "null")
    ]
    assert rows(db, "SELECT 9223372036854775807 + 0, -9223372036854775808") == [
        (9223372036854775807, -9223372036854775808)
    ]
    assert rows(db, "SELECT i, sum(i) OVER (ORDER BY i) FROM (SELECT 1 AS i UNION ALL SELECT 2)") == [(1, 1), (2, 3)]
    assert rows(db, "SELECT length(zeroblob(10)), length(randomblob(4))") == [(10, 4)]


def test_rtree_and_fts4(db: AnyConnection) -> None:
    db.execute("CREATE VIRTUAL TABLE r USING rtree(id, x0, x1)")
    db.execute("INSERT INTO r VALUES (1, 0, 10), (2, 20, 30)")
    assert rows(db, "SELECT id FROM r WHERE x0 <= 5 AND x1 >= 5") == [(1,)]
    db.execute("CREATE VIRTUAL TABLE f4 USING fts4(body)")
    db.execute("INSERT INTO f4 VALUES ('the quick brown fox')")
    assert rows(db, "SELECT body FROM f4 WHERE f4 MATCH 'quick'") == [("the quick brown fox",)]


def test_explain(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (k PRIMARY KEY)")
    (plan,) = rows(db, "EXPLAIN QUERY PLAN SELECT * FROM t WHERE k = 'a'")
    assert plan[-1] == "SEARCH t USING COVERING INDEX sqlite_autoindex_t_1 (k=?)"
    assert rows(db, "EXPLAIN SELECT 1")[0][1] == "Init"


def test_reindex(db: AnyConnection) -> None:
    db.execute("CREATE TABLE t (x)")
    db.execute("CREATE INDEX tx ON t (x)")
    db.execute("REINDEX")
    db.execute("REINDEX tx")
