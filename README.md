# pylibsql

A pure-Python, `sqlite3`-compatible DB-API 2.0 driver for [libSQL](https://github.com/tursodatabase/libsql) servers
over the Hrana protocol (HTTP), with a SQLAlchemy dialect to follow.

Not to be confused with [libsql/pylibsql](https://github.com/libsql/pylibsql), a 2023 C binding for local libSQL files
that was never released on PyPI: this package is a separate, pure-Python driver for libSQL servers.

On PyPI as `pylibsql-community`, imported as `pylibsql`:

```sh
pip install pylibsql-community
```

```python
import pylibsql
```

Work in progress, not usable yet: 0.0.1 only claims the name. See the
[0.1.0 milestone](https://github.com/bruno-gelb/pylibsql-community/milestone/1).

## Differences from sqlite3

A local path or a `file:` URI opens stdlib `sqlite3` itself, so everything below is about server URLs only. The test
suite runs the same tests on stdlib `sqlite3`, on pylibsql with a file and on pylibsql with `libsql-server`; these are
the differences it found, each pinned down by a test.

### What the server refuses

- **Files, journal and locking are the server's.** `PRAGMA journal_mode = …`, `busy_timeout = …`, `synchronous = …`,
  `cache_size = …`, `temp_store = …`, `wal_checkpoint`, `optimize`, `incremental_vacuum`, `VACUUM`, `VACUUM INTO`,
  `ANALYZE` and `ATTACH` fail with `OperationalError: unsupported statement: …`. Reading them works: `journal_mode` is
  `wal`, `synchronous` is 1 (NORMAL), and `busy_timeout` is 100, since the server waits for locks itself.
- **Only three connection settings can be changed:** `PRAGMA foreign_keys`, `defer_foreign_keys` and `user_version`.
  Others, such as `query_only`, `recursive_triggers` and `case_sensitive_like`, are refused.
- **No temporary tables, views or triggers:** `CREATE TEMP …` is refused.
- **Python can't run inside the server.** `create_function`, `create_aggregate`, `create_window_function`,
  `create_collation`, `set_authorizer`, `set_progress_handler`, `interrupt`, `backup`, `serialize`, `deserialize`,
  `iterdump`, `blobopen`, `load_extension`, `enable_load_extension`, `getlimit` and `setlimit` raise
  `NotSupportedError`, saying why.
- **`setconfig()` and `getconfig()`** take only `SQLITE_DBCONFIG_ENABLE_FKEY`.
- **Infinite floats** can't be sent or read: Hrana's JSON has no way to carry them, so they raise `DataError`.

### What behaves differently

- **Foreign keys are on by default**; SQLite has them off. Turn them off with `PRAGMA foreign_keys = OFF`.
- **Errors carry primary codes only:** `sqlite_errorname` is `SQLITE_CONSTRAINT` where sqlite3 says
  `SQLITE_CONSTRAINT_UNIQUE`. Exception classes and messages match sqlite3.
- **A script with a syntax error runs nothing.** The server parses the whole `executescript()` script first, while
  sqlite3 runs the statements before the error. In a script, the syntax error may name the token after the `;`.
- **A lone word in a script is skipped:** after a script's first statement, the server skips a statement that is a
  single word or number (`asdf;`) and runs the rest; sqlite3 raises a syntax error.
- **TCL-style parameter names** (`$a::b`, `$a(b)`) are refused.
- **Text that isn't valid UTF-8** (made with `CAST(? AS TEXT)` or `||` from bytes) can't be returned: the request
  fails with `OperationalError`. sqlite3 hands such text to `text_factory`.
- **`timeout=` has no effect:** a second writer waits on the server for the lock instead of failing with
  "database is locked" after `timeout` seconds; the 5-second limit below bounds the wait.
- **Transactions hold the write lock for at most 5 seconds.** After that the server gives the lock to the next writer,
  and the transaction's next statement fails with `OperationalError` (stream expired). Keep transactions short, and
  don't wait on the network inside one.
- **The connection's stream expires after 10 idle seconds.** pylibsql opens a new one and sets `foreign_keys` back
  as it was, unless a transaction was open, which then fails as above. A `foreign_keys` change made inside
  `executescript()` is not remembered. `total_changes` counts per stream, so it starts again from 0.
- **`mode=ro`** (in the URL) is checked by pylibsql, not enforced by the server: before a statement first runs, the
  server's `describe` says whether it writes, and writes fail as in sqlite3. `executescript()` is refused on such a
  connection. For a guarantee, use a read-only token.
- **`set_trace_callback`** sees statements when the server's answer comes back; a script is traced whole if it
  succeeded and not at all if it failed.
- **`generate_series`** is built into the server; stdlib `sqlite3` usually lacks it.

FTS5 (with the trigram tokenizer), FTS4, R*Tree, JSON (`->`, `->>`, `json_each`, JSONB), generated columns, `STRICT`
tables, upsert, `RETURNING`, `WITH RECURSIVE`, window functions, savepoints, triggers, views, `ALTER TABLE` and the
schema PRAGMAs (`table_info`, `table_xinfo`, `index_list`, `foreign_key_list`, `foreign_key_check`,
`integrity_check`) work as with a local file.

## Development

```sh
uv sync
docker compose up -d   # a libsql-server on 127.0.0.1:8080 for the tests
uv run pytest
pre-commit install     # gitleaks, ruff and ty on every commit
```

The tests that need the server skip when none is running. Point them at another one with `PYLIBSQL_TEST_URL`.
CI runs everything on Python 3.14 and 3.15 against the same server image.

## License

MIT
