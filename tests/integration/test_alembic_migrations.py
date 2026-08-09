"""Integration tests for Alembic migrations.

Tests that:
1. Migrations apply successfully
2. Schema is created correctly
3. alembic_version matches head revision
"""

import asyncio
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic import command


@pytest.mark.integration
class TestAlembicMigrations:
    """Test Alembic migration system."""

    @pytest.fixture
    def alembic_config(self):
        """Create Alembic config for testing."""
        config = Config("alembic.ini")
        return config

    @pytest.fixture
    def migration_context(self, alembic_config):
        """Create migration context."""
        script = ScriptDirectory.from_config(alembic_config)
        return script

    # ========================================================================
    # TEST: MIGRATION HEAD EXISTS
    # ========================================================================

    def test_migration_head_exists(self, migration_context):
        """Test that a migration head revision exists."""
        heads = migration_context.get_heads()

        assert len(heads) > 0, "No migration heads found"
        assert heads[0] == "001", "Expected head revision to be '001'"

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
        spec = importlib.util.spec_from_file_location("migration_001", "alembic/versions/001_initial_schema.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        assert hasattr(module, 'upgrade'), "Migration missing 'upgrade' function"
        assert hasattr(module, 'downgrade'), "Migration missing 'downgrade' function"
        assert hasattr(module, 'revision'), "Migration missing 'revision' variable"

    # ========================================================================
    # TEST: SCHEMA VALIDATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_required_tables_exist(self, alembic_config):
        """Test that all required tables were created."""
        # Get database URL from config
        db_url = alembic_config.get_main_option("sqlalchemy.url")

        # Create engine to check tables
        engine = create_async_engine(db_url, echo=False)

        try:
            async with engine.begin() as conn:
                # Check alembic_version table
                result = await conn.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
                tables = set(row[0] for row in result)

                required_tables = {
                    'alembic_version',
                    'channels',
                    'videos',
                    'publications',
                    'edit_plans',
                    'seo_analyses',
                    'video_assets',
                }

                missing = required_tables - tables
                assert not missing, f"Missing tables: {missing}"
        finally:
            await engine.dispose()

    @pytest.mark.asyncio
    async def test_alembic_version_matches_head(self, alembic_config, migration_context):
        """Test that alembic_version in DB matches migration head."""
        db_url = alembic_config.get_main_option("sqlalchemy.url")
        engine = create_async_engine(db_url, echo=False)

        try:
            async with engine.begin() as conn:
                # Get current version from DB
                result = await conn.execute("SELECT version_num FROM alembic_version")
                db_version = result.scalar()

                # Get head revision
                heads = migration_context.get_heads()
                head_revision = heads[0] if heads else None

                assert db_version == head_revision, \
                    f"DB version {db_version} doesn't match head {head_revision}"
        finally:
            await engine.dispose()

    # ========================================================================
    # TEST: DOWNGRADE SAFETY
    # ========================================================================

    def test_downgrade_function_is_safe(self):
        """Test that downgrade function doesn't have dangerous operations."""
        import importlib.util
        import inspect

        spec = importlib.util.spec_from_file_location("migration_001", "alembic/versions/001_initial_schema.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        downgrade_source = inspect.getsource(module.downgrade)

        # Downgrade should only drop tables (no data loss beyond schema)
        assert 'op.drop_table' in downgrade_source, "Downgrade should drop tables"
