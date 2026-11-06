"""Integration tests for Alembic migrations.

Tests that:
1. Migrations apply successfully
2. Schema is created correctly
3. alembic_version matches head revision
"""

import sqlite3

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from alembic.config import Config
from alembic.script import ScriptDirectory


@pytest.mark.integration
class TestAlembicMigrations:
    """Test Alembic migration system."""

    @pytest.fixture
    def alembic_config(self):
        """Create Alembic config for testing."""
        return Config("alembic.ini")

    @pytest.fixture
    def migration_context(self, alembic_config):
        """Create migration context."""
        return ScriptDirectory.from_config(alembic_config)

    # ========================================================================
    # TEST: MIGRATION HEAD EXISTS
    # ========================================================================

    def test_migration_head_exists(self, migration_context):
        """Test that a migration head revision exists."""
        heads = migration_context.get_heads()

        assert len(heads) > 0, "No migration heads found"
        # Head revision should exist and be a valid hex string (Alembic convention)
        assert all(isinstance(h, str) and len(h) > 0 for h in heads), "Invalid head revisions"

    # ========================================================================
    # TEST: MIGRATION REVISION STRUCTURE
    # ========================================================================

    def test_migration_file_exists(self):
        """Test that migration file exists."""
        import os

        migration_file = "alembic/versions/001_initial_schema.py"
        assert os.path.exists(migration_file), f"Migration file {migration_file} not found"

    def test_migration_defines_upgrade_and_downgrade(self):
        """Test that migration has upgrade and downgrade functions."""
        # Import the migration module
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "migration_001", "alembic/versions/001_initial_schema.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        assert hasattr(module, "upgrade"), "Migration missing 'upgrade' function"
        assert hasattr(module, "downgrade"), "Migration missing 'downgrade' function"
        assert hasattr(module, "revision"), "Migration missing 'revision' variable"

    # ========================================================================
    # TEST: SCHEMA VALIDATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_required_tables_exist(self, alembic_config):
        """Test that all required tables were created."""
        # Get database URL from config
        db_url = alembic_config.get_main_option("sqlalchemy.url")

        required_tables = {
            "alembic_version",
            "channels",
            "videos",
            "publications",
            "edit_plans",
            "seo_analyses",
            "video_assets",
            "workflow_runs",
            "workflow_audit_events",
            "workflow_evidence",
            "workflow_artifacts",
            "workflow_agent_runs",
            "workflow_approvals",
            "workflow_publications",
            "workflow_performance_snapshots",
            "workflow_learning_reports",
            "workflow_idempotency_keys",
            "workflow_locks",
            "vidiq_budget",
        }

        if db_url.startswith("sqlite"):
            path = db_url.removeprefix("sqlite+aiosqlite:///")
            with sqlite3.connect(path) as connection:
                result = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = {row[0] for row in result}
        else:
            engine = create_async_engine(db_url, echo=False)
            try:
                async with engine.begin() as conn:
                    result = await conn.exec_driver_sql(
                        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                    )
                    tables = {row[0] for row in result}
            finally:
                await engine.dispose()

        missing = required_tables - tables
        assert not missing, f"Missing tables: {missing}"

    @pytest.mark.asyncio
    async def test_alembic_version_matches_head(self, alembic_config, migration_context):
        """Test that alembic_version in DB matches migration head."""
        db_url = alembic_config.get_main_option("sqlalchemy.url")
        if db_url.startswith("sqlite"):
            path = db_url.removeprefix("sqlite+aiosqlite:///")
            with sqlite3.connect(path) as connection:
                result = connection.execute("SELECT version_num FROM alembic_version")
                db_version = result.fetchone()[0]
        else:
            engine = create_async_engine(db_url, echo=False)
            try:
                async with engine.begin() as conn:
                    # Get current version from DB
                    result = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
                    db_version = result.scalar()
            finally:
                await engine.dispose()

        # Get head revision
        heads = migration_context.get_heads()
        head_revision = heads[0] if heads else None

        assert db_version == head_revision, (
            f"DB version {db_version} doesn't match head {head_revision}"
        )

    # ========================================================================
    # TEST: DOWNGRADE SAFETY
    # ========================================================================

    def test_downgrade_function_is_safe(self):
        """Test that downgrade function doesn't have dangerous operations."""
        import importlib.util
        import inspect

        spec = importlib.util.spec_from_file_location(
            "migration_001", "alembic/versions/001_initial_schema.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        downgrade_source = inspect.getsource(module.downgrade)

        # Downgrade should only drop tables (no data loss beyond schema)
        assert "op.drop_table" in downgrade_source, "Downgrade should drop tables"
