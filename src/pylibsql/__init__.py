"""Unofficial sqlite3-compatible DB-API 2.0 driver for libSQL and Turso over HTTP (Hrana)."""

from importlib.metadata import version

__version__ = version("pylibsql")

__all__ = ["__version__"]
