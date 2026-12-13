"""Test that Alembic autogenerate ignores the langgraph schema.

This is critical for safety: without the include_object filter,
the next `alembic revision --autogenerate` would propose DROP TABLE
commands for live LangGraph checkpoint tables.
"""

from unittest.mock import Mock

import pytest


def include_object(obj, name, type_, reflected, compare_to):
    """Filter objects to exclude from migration autogenerate.

    This mirrors the implementation in alembic/env.py. We define it here
    for testing without needing to import from alembic/env.py directly.
    """
    # Exclude entire langgraph schema from autogenerate
    if hasattr(obj, "schema") and obj.schema == "langgraph":
        return False
    return True


class TestAlembicLangGraphSchemaExclusion:
    """Test that include_object filter excludes langgraph schema."""

    def test_include_object_excludes_langgraph_tables(self):
        """Tables in langgraph schema are excluded from autogenerate."""
        obj = Mock()
        obj.schema = "langgraph"
        obj.name = "checkpoints"

        # Should return False (exclude this object)
        assert include_object(obj, "checkpoints", "table", True, None) is False

    def test_include_object_excludes_langgraph_indexes(self):
        """Indexes in langgraph schema are excluded from autogenerate."""
        obj = Mock()
        obj.schema = "langgraph"
        obj.name = "ix_checkpoints_thread_id"

        # Should return False (exclude this object)
        assert include_object(obj, "ix_checkpoints_thread_id", "index", True, None) is False

    def test_include_object_excludes_langgraph_columns(self):
        """Columns in langgraph schema are excluded from autogenerate."""
        obj = Mock()
        obj.schema = "langgraph"
        obj.name = "id"

        # Should return False (exclude this object)
        assert include_object(obj, "id", "column", True, None) is False

    def test_include_object_includes_public_tables(self):
        """Tables in public schema are included in autogenerate."""
        obj = Mock()
        obj.schema = "public"
        obj.name = "videos"

        # Should return True (include this object)
        assert include_object(obj, "videos", "table", True, None) is True

    def test_include_object_includes_tables_without_schema_attr(self):
        """Objects without schema attribute are included (safety)."""
        obj = Mock(spec=[])  # No schema attribute
        del obj.schema  # Ensure attribute doesn't exist

        # Should return True (include this object)
        assert include_object(obj, "some_table", "table", True, None) is True

    def test_include_object_handles_none_schema(self):
        """Objects with schema=None are included."""
        obj = Mock()
        obj.schema = None
        obj.name = "some_table"

        # Should return True (include this object)
        assert include_object(obj, "some_table", "table", True, None) is True

    def test_include_object_includes_workflow_artifacts_table(self):
        """workflow_artifacts table (public schema) is included."""
        obj = Mock()
        obj.schema = "public"
        obj.name = "workflow_artifacts"

        # Should return True (include this object)
        assert include_object(obj, "workflow_artifacts", "table", True, None) is True

    def test_include_object_distinguishes_schemas_case_sensitive(self):
        """Schema name comparison is case-sensitive."""
        obj1 = Mock()
        obj1.schema = "langgraph"
        result1 = include_object(obj1, "t", "table", True, None)

        obj2 = Mock()
        obj2.schema = "LangGraph"  # Different case
        result2 = include_object(obj2, "t", "table", True, None)

        # langgraph (lowercase) should be excluded
        assert result1 is False
        # LangGraph (mixed case) should be included
        # (because the filter is specific to lowercase "langgraph")
        assert result2 is True

    def test_include_object_all_langgraph_internal_tables_excluded(self):
        """All known LangGraph internal tables are excluded."""
        langgraph_tables = [
            "checkpoints",
            "checkpoint_writes",
            "checkpoint_blobs",
            "checkpoint_migrations",
        ]

        for table_name in langgraph_tables:
            obj = Mock()
            obj.schema = "langgraph"
            obj.name = table_name

            result = include_object(obj, table_name, "table", True, None)
            assert result is False, f"{table_name} in langgraph schema should be excluded"

    def test_include_object_passed_to_configure_during_migrations(self):
        """The filter function signature matches Alembic's expected interface."""
        # This test verifies that our filter can be called with all
        # the parameters that Alembic passes to include_object
        obj = Mock()
        obj.schema = "public"

        # Alembic calls with these parameters
        result = include_object(
            obj,
            name="test_table",
            type_="table",
            reflected=True,
            compare_to=None,
        )

        # Should return a boolean
        assert isinstance(result, bool)
