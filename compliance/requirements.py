"""What the suite may expect of SQLite on libsql-server: SQLAlchemy's defaults, minus what the server can't do."""

from sqlalchemy.testing import exclusions
from sqlalchemy.testing.requirements import SuiteRequirements


class Requirements(SuiteRequirements):
    @property
    def schemas(self):
        """SQLite's schemas are attached databases; the server refuses ATTACH."""
        return exclusions.closed()

    @property
    def views(self):
        return exclusions.open()

    @property
    def temp_table_reflection(self):
        """The server refuses CREATE TEMP TABLE."""
        return exclusions.closed()

    @property
    def temporary_tables(self):
        return exclusions.closed()

    # what SQLite reflects, and how, as SQLAlchemy's own test requirements have it for sqlite

    @property
    def reflect_table_options(self):
        """WITHOUT ROWID and STRICT."""
        return exclusions.open()

    @property
    def reflects_pk_names(self):
        return exclusions.open()

    @property
    def implicitly_named_constraints(self):
        """SQLite leaves a constraint without a name unnamed."""
        return exclusions.closed()

    @property
    def parens_in_union_contained_select_w_limit_offset(self):
        """SQLite doesn't take a SELECT in parentheses inside a UNION."""
        return exclusions.closed()

    @property
    def parens_in_union_contained_select_wo_limit_offset(self):
        return exclusions.closed()
