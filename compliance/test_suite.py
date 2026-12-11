"""SQLAlchemy's dialect compliance suite, with the requirements in requirements.py."""

from sqlalchemy import MetaData, inspect
from sqlalchemy.testing import combinations, eq_, requires
from sqlalchemy.testing.suite import *
from sqlalchemy.testing.suite import ComponentReflectionTest as _ComponentReflectionTest


class ComponentReflectionTest(_ComponentReflectionTest):
    @combinations((True, requires.views), False, argnames="views")
    def test_metadata(self, connection, views):  # ty: ignore[incompatible-method-override]: no use_schema
        """The suite's own, without a schema: it reflects test_schema whether or not `schemas` is supported."""
        metadata = MetaData()
        metadata.reflect(connection, views=views, resolve_fks=False)
        inspector = inspect(connection)
        tables = inspector.get_table_names()
        if views:
            tables += inspector.get_view_names()
        eq_(sorted(metadata.tables), sorted(tables))
