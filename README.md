# pylibsql

Community project; not affiliated with or endorsed by the libSQL maintainers.

Not to be confused with [libsql/pylibsql](https://github.com/libsql/pylibsql), a 2023 C binding for local libSQL files
that was never released on PyPI: this package is a separate, pure-Python driver for libSQL servers.

A pure-Python, `sqlite3`-compatible DB-API 2.0 driver for [libSQL](https://github.com/tursodatabase/libsql) servers
over the Hrana protocol (HTTP), with a SQLAlchemy dialect to follow.

On PyPI as `pylibsql-community`, imported as `pylibsql`:

```sh
pip install pylibsql-community
```

```python
import pylibsql
```

Work in progress, not usable yet: 0.0.1 only claims the name. See the
[0.1.0 milestone](https://github.com/bruno-gelb/pylibsql-community/milestone/1).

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
