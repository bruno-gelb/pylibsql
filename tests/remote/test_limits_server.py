"""What a remote connection can't do fails at the call, with NotSupportedError and the reason."""

import sqlite3

import pytest

import pylibsql

UNSUPPORTED = {
    "create_function": ("f", 1, abs),
    "create_aggregate": ("f", 1, object),
    "create_window_function": ("f", 1, object),
    "create_collation": ("c", lambda a, b: 0),
    "set_authorizer": (None,),
    "set_progress_handler": (None, 1),
    "interrupt": (),
    "backup": (None,),
    "serialize": (),
    "deserialize": (b"",),
    "iterdump": (),
    "blobopen": ("t", "x", 1),
    "load_extension": ("ext",),
    "enable_load_extension": (True,),
    "getlimit": (sqlite3.SQLITE_LIMIT_LENGTH,),
    "setlimit": (sqlite3.SQLITE_LIMIT_LENGTH, 1),
}


@pytest.mark.parametrize(("name", "args"), UNSUPPORTED.items(), ids=list(UNSUPPORTED))
def test_unsupported_methods(server_url: str, name: str, args: tuple) -> None:
    connection = pylibsql.connect(server_url)
    with pytest.raises(
        sqlite3.NotSupportedError, match=f"^{name}\\(\\) is not available on a remote libSQL connection: "
    ):
        getattr(connection, name)(*args)
    assert getattr(pylibsql.Connection, name).__name__ == name
    connection.close()
    with pytest.raises(sqlite3.ProgrammingError, match="Cannot operate on a closed database"):
        getattr(connection, name)(*args)  # a closed connection says so first, as in sqlite3


def test_every_sqlite3_connection_attribute_exists(server_url: str) -> None:
    connection = pylibsql.connect(server_url)
    public = {name for name in dir(sqlite3.Connection) if not name.startswith("_")}
    assert public - {name for name in dir(connection) if not name.startswith("_")} == set()
    connection.close()
    assert pylibsql.Connection.IntegrityError is sqlite3.IntegrityError


def test_other_config_options_are_unsupported(server_url: str) -> None:
    connection = pylibsql.connect(server_url)
    with pytest.raises(
        sqlite3.NotSupportedError, match="only SQLITE_DBCONFIG_ENABLE_FKEY.*not SQLITE_DBCONFIG_DEFENSIVE"
    ):
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
    with pytest.raises(sqlite3.NotSupportedError):
        connection.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
    connection.close()


def test_read_only_refuses_scripts(server_url: str) -> None:
    connection = pylibsql.connect(f"{server_url}?mode=ro")
    with pytest.raises(sqlite3.NotSupportedError, match="executescript\\(\\) is not available on a read-only"):
        connection.executescript("SELECT 1;")
    connection.close()


@pytest.mark.parametrize("mode", ["rw", "rwc"])
def test_read_write_modes(server_url: str, mode: str) -> None:
    connection = pylibsql.connect(f"{server_url}?mode={mode}", autocommit=True)
    connection.execute("CREATE TABLE t (x)")
    connection.close()


def test_bad_mode(server_url: str) -> None:
    with pytest.raises(sqlite3.InterfaceError, match="mode must be ro, rw or rwc"):
        pylibsql.connect(f"{server_url}?mode=memory")


def test_total_changes_does_not_show_in_the_trace(server_url: str) -> None:
    connection = pylibsql.connect(server_url)
    seen: list[str] = []
    connection.set_trace_callback(seen.append)
    assert connection.total_changes == 0
    connection.getconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY)
    connection.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY)
    connection.executescript("SELECT 1;")
    assert seen == ["SELECT 1;"]
    connection.close()
