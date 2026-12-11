import sqlite3
from pathlib import Path

import pytest

from pylibsql._url import Remote, follow_base_url, is_remote, parse_remote


@pytest.mark.parametrize(
    ("database", "remote"),
    [
        ("libsql://db-org.turso.io", True),
        ("LIBSQL://db-org.turso.io", True),
        ("https://db.example.com", True),
        ("http://127.0.0.1:8080", True),
        ("wss://db-org.turso.io", True),
        ("ws://localhost:8080", True),
        ("app.db", False),
        (":memory:", False),
        ("file:app.db?mode=ro", False),
        ("file:///tmp/app.db", False),
        ("/srv/data/app.db", False),
        ("C:\\data\\app.db", False),
        ("ftp://example.com/db", False),
        (Path("app.db"), False),
        (b"app.db", False),
    ],
)
def test_is_remote(database: object, remote: bool) -> None:
    assert is_remote(database) is remote


@pytest.mark.parametrize(
    ("database", "url", "token"),
    [
        ("libsql://db-org.turso.io", "https://db-org.turso.io", None),
        ("libsql://db-org.turso.io/", "https://db-org.turso.io", None),
        ("libsql://localhost:8080?tls=0", "http://localhost:8080", None),
        ("libsql://localhost:8080?tls=1", "https://localhost:8080", None),
        ("libsql://db-org.turso.io?authToken=abc", "https://db-org.turso.io", "abc"),
        ("https://db.example.com/proxy/db1/", "https://db.example.com/proxy/db1", None),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080", None),
        ("wss://db-org.turso.io", "https://db-org.turso.io", None),
        ("ws://localhost:8080", "http://localhost:8080", None),
    ],
)
def test_parse_remote(database: str, url: str, token: str | None) -> None:
    assert parse_remote(database) == Remote(url=url, auth_token=token)


def test_auth_token_argument() -> None:
    assert parse_remote("libsql://db-org.turso.io", "tok").auth_token == "tok"


def test_token_is_not_in_the_repr() -> None:
    assert "secret" not in repr(parse_remote("libsql://db-org.turso.io", "secret"))


@pytest.mark.parametrize(
    ("database", "message"),
    [
        ("libsql://db-org.turso.io?authToken=a", "given twice"),
        ("https://db.example.com?tls=0", "unsupported parameter"),
        ("libsql://db-org.turso.io?tls=no", "tls must be 0 or 1"),
        ("libsql://db-org.turso.io?foo=1", "unsupported parameter"),
        ("libsql://user:pass@db-org.turso.io", "credentials in the URL"),
        ("libsql://db-org.turso.io#x", "fragment"),
        ("libsql://", "no host"),
        ("ftp://example.com", "not a libSQL server URL"),
    ],
)
def test_parse_remote_refuses(database: str, message: str) -> None:
    with pytest.raises(sqlite3.InterfaceError, match=message):
        parse_remote(database, "b" if "authToken" in database else None)


def test_errors_never_show_the_token() -> None:
    with pytest.raises(sqlite3.InterfaceError) as caught:
        parse_remote("ftp://example.com?authToken=secret")
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        (None, "https://db.turso.io"),
        ("", "https://db.turso.io"),
        ("https://db.turso.io/node/3/", "https://db.turso.io/node/3"),
        ("https://db.turso.io:8443", "https://db.turso.io:8443"),
        ("https://DB.turso.io", "https://DB.turso.io"),
        ("https://evil.example.com", "https://db.turso.io"),
        ("http://db.turso.io", "https://db.turso.io"),
        ("ftp://db.turso.io", "https://db.turso.io"),
    ],
)
def test_follow_base_url(base_url: str | None, expected: str) -> None:
    assert follow_base_url("https://db.turso.io", base_url) == expected


@pytest.mark.parametrize(
    ("query", "read_only"), [("", False), ("?mode=ro", True), ("?mode=rw", False), ("?mode=rwc", False)]
)
def test_mode(query: str, read_only: bool) -> None:
    remote = parse_remote(f"libsql://db.example.com{query}")
    assert remote.read_only is read_only
    assert remote.url == "https://db.example.com"


@pytest.mark.parametrize("mode", ["memory", "RO", ""])
def test_bad_mode(mode: str) -> None:
    with pytest.raises(sqlite3.InterfaceError, match="mode must be ro, rw or rwc"):
        parse_remote(f"libsql://db.example.com?mode={mode}")
