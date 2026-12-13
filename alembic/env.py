import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from src.infrastructure.persistence.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    """Filter objects to exclude from migration autogenerate.

    Specifically excludes the 'langgraph' schema and its contents. This is
    crucial because LangGraph checkpoint tables (checkpoints, writes, etc.)
    are created and managed by AsyncPostgresSaver.setup(), not by Alembic.

    Without this filter, the next `alembic revision --autogenerate` would
    propose DROP TABLE commands for live checkpoint tables, potentially
    causing data loss.

    Args:
        obj: The SQLAlchemy object (Table, Index, Column, etc.)
        name: Object name
        type_: Object type ('table', 'index', 'column', etc.)
        reflected: Whether the object was reflected from the database
        compare_to: The target metadata object (if any)

    Returns:
        False if the object is in the langgraph schema (ignore it),
        True otherwise (include it in migration).
    """
    # Exclude entire langgraph schema from autogenerate
    if hasattr(obj, "schema") and obj.schema == "langgraph":
        return False
    return True


def do_run_migrations(connection):
    """Execute migrations within a sync connection context."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations asynchronously with AsyncEngine."""
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        raise RuntimeError("sqlalchemy.url not configured in alembic.ini")

    connectable = create_async_engine(
        url,
        poolclass=pool.NullPool,
    )

    async with connectable.begin() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_offline() -> None:
    """Run migrations in offline mode (generates SQL)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in online mode (executes against database)."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
