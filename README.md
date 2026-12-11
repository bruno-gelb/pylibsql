# pylibsql

Unofficial; not affiliated with or endorsed by Turso.

A pure-Python, `sqlite3`-compatible DB-API 2.0 driver for [libSQL](https://github.com/tursodatabase/libsql) and
[Turso](https://turso.tech) over the Hrana protocol (HTTP), with a SQLAlchemy dialect to follow. Work in progress:
see the [0.1.0 milestone](https://github.com/bruno-gelb/pylibsql/milestone/1).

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
