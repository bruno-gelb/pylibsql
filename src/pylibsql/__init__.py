"""Community sqlite3-compatible DB-API 2.0 driver for libSQL servers over HTTP (Hrana)."""

from importlib.metadata import version

__version__ = version("pylibsql-community")

__all__ = ["__version__"]
