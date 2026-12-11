"""Which database a `connect()` argument names: a libSQL server URL, or a local file for stdlib sqlite3."""

import sqlite3
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlsplit, urlunsplit

# libsql:// is what Turso hands out; ws:// and wss:// too, from clients that speak Hrana over WebSocket. All of them
# name the same server, which also speaks HTTP, so they map to http:// and https://.
_REMOTE_SCHEMES = {"libsql": "https", "https": "https", "http": "http", "wss": "https", "ws": "http"}


@dataclass(frozen=True, slots=True)
class Remote:
    """A libSQL server: the HTTP base URL of the database, and the token to send, if any."""

    url: str
    auth_token: str | None = field(default=None, repr=False)
    read_only: bool = False


def is_remote(database: object) -> bool:
    if not isinstance(database, str):
        return False  # bytes and os.PathLike are file paths, as in sqlite3.connect
    scheme, separator, _ = database.partition("://")
    return bool(separator) and scheme.lower() in _REMOTE_SCHEMES


def parse_remote(database: str, auth_token: str | None = None) -> Remote:
    """The server a `libsql://`, `https://`, `http://`, `wss://` or `ws://` URL names.

    Query parameters: `authToken` (the same as the `auth_token` argument; give one or the other), `mode=ro` for a
    read-only connection (`rw` and `rwc` are the default), and, for `libsql://` only, `tls=0` for a server without
    TLS (a local `libsql-server`). Anything else in the query, a user name or password, or a fragment is refused
    rather than ignored.
    """
    parts = urlsplit(database)
    scheme = parts.scheme.lower()
    if scheme not in _REMOTE_SCHEMES:
        raise _error(f"not a libSQL server URL: {_redact(database)!r}")
    if parts.username is not None or parts.password is not None:
        raise _error("credentials in the URL are not supported: pass the token as auth_token")
    if parts.fragment:
        raise _error(f"unexpected fragment in the database URL: #{parts.fragment}")
    if not parts.hostname:
        raise _error(f"no host in the database URL: {_redact(database)!r}")

    http_scheme = _REMOTE_SCHEMES[scheme]
    query_token = None
    read_only = False
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        match name:
            case "authToken":
                query_token = value
            case "mode":
                if value not in ("ro", "rw", "rwc"):
                    raise _error(f"mode must be ro, rw or rwc on a libSQL server, not {value!r}")
                read_only = value == "ro"
            case "tls" if scheme == "libsql":
                if value not in ("0", "1"):
                    raise _error(f"tls must be 0 or 1, not {value!r}")
                http_scheme = "http" if value == "0" else "https"
            case _:
                raise _error(f"unsupported parameter in the database URL: {name!r}")
    if query_token is not None and auth_token is not None:
        raise _error("the token is given twice: as authToken in the URL and as auth_token")

    url = urlunsplit((http_scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    return Remote(url=url, auth_token=auth_token if auth_token is not None else query_token, read_only=read_only)


def follow_base_url(current: str, base_url: str | None) -> str:
    """The URL for the next request of a stream, after the server answered with `base_url`.

    The server may move a stream to another URL (to keep it on one node). It may only move it within the same host and
    scheme: the next request carries the auth token, which must not go anywhere else. Otherwise the stream stays where
    it is.
    """
    if not base_url:
        return current
    old, new = urlsplit(current), urlsplit(base_url)
    if (new.scheme.lower(), new.hostname) != (old.scheme.lower(), old.hostname):
        return current
    return urlunsplit((new.scheme, new.netloc, new.path.rstrip("/"), "", ""))


def _redact(url: str) -> str:
    """The URL without its query, which may hold the token."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))


def _error(message: str) -> sqlite3.InterfaceError:
    return sqlite3.InterfaceError(message)
