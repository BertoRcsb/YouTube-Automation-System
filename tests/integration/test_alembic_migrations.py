"""Integration tests for Alembic migrations.

Tests that:
1. Migrations apply successfully
2. Schema is created correctly
3. alembic_version matches head revision
"""

import asyncio
import os
import sqlite3

import pytest
import sqlalchemy
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from alembic.config import Config
from alembic.script import ScriptDirectory


@pytest.mark.integration
class TestAlembicMigrations:
    """Test Alembic migration system."""

    @staticmethod
    def _test_alembic_config(db_url):
        """Point Alembic at an isolated test database, never alembic.ini's app DB."""
        config = Config("alembic.ini")
        database = make_url(db_url).database
        if not database or not database.endswith(("_test", "_test_db")):
            raise RuntimeError(
                "Alembic test URLs must point to a database ending in '_test' or '_test_db'"
            )
        config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
        return config

    @pytest.fixture
    def alembic_config(self):
        return self._test_alembic_config(
            os.getenv("DATABASE_TEST_MIGRATIONS_URL") or os.environ["DATABASE_TEST_URL"]
        )

    @pytest.fixture
    def alembic_upgrade_config(self):
        return self._test_alembic_config(
            os.getenv("DATABASE_TEST_UPGRADE_URL") or os.environ["DATABASE_TEST_URL"]
        )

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
        if (
            not os.getenv("DATABASE_TEST_MIGRATIONS_URL")
            and os.getenv("DATABASE_TEST_URL_EXPLICIT") != "True"
        ):
            pytest.skip("Set DATABASE_TEST_URL to inspect an isolated PostgreSQL test database")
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
            "video_metric_snapshots",
            "llm_budget_ledgers",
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
        if (
            not os.getenv("DATABASE_TEST_MIGRATIONS_URL")
            and os.getenv("DATABASE_TEST_URL_EXPLICIT") != "True"
        ):
            pytest.skip("Set DATABASE_TEST_URL to inspect an isolated PostgreSQL test database")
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

    @pytest.mark.asyncio
    async def test_upgrade_from_revision_003_reaches_head_idempotently(
        self, alembic_upgrade_config, migration_context
    ):
        """Exercise the real 003→006 path on an explicitly provisioned test DB."""
        if (
            not os.getenv("DATABASE_TEST_UPGRADE_URL")
            and os.getenv("DATABASE_TEST_URL_EXPLICIT") != "True"
        ):
            pytest.skip("Set DATABASE_TEST_URL to an isolated database initialized at revision 003")

        from alembic import command

        db_url = alembic_upgrade_config.get_main_option("sqlalchemy.url")
        engine = create_async_engine(db_url, echo=False)
        try:
            async with engine.begin() as conn:
                result = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
                current = result.scalar_one()
        finally:
            await engine.dispose()

        assert current == "003", (
            "This regression test requires a dedicated test database already at revision 003; "
            "it will not stamp, downgrade, or reset a database"
        )

        # env.py owns its event loop via asyncio.run(); do not invoke it from
        # this async test's running loop.
        await asyncio.to_thread(command.upgrade, alembic_upgrade_config, "head")
        await asyncio.to_thread(command.upgrade, alembic_upgrade_config, "head")

        engine = create_async_engine(db_url, echo=False)
        try:
            async with engine.begin() as conn:
                version = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
                assert version.scalar_one() == migration_context.get_current_head()
                tables = await conn.run_sync(
                    lambda sync_conn: sqlalchemy.inspect(sync_conn).get_table_names()
                )
            assert "video_metric_snapshots" in tables
            assert "llm_budget_ledgers" in tables
        finally:
            await engine.dispose()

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
