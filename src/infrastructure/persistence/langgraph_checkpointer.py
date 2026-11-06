"""LangGraph checkpoint persistence with async Postgres or in-memory storage.

Provides DSN conversion from SQLAlchemy format (postgresql+asyncpg://) to
psycopg3 format (postgresql://), and builders for PostgresSaver (with async
methods) or MemorySaver based on environment configuration.

The LangGraph schema is isolated in its own Postgres schema to avoid
conflicts with the SQLAlchemy ORM models and to preserve business audit
trail separation (workflow_* tables vs. checkpoint blobs).
"""

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator
from urllib.parse import ParseResult, urlparse, urlunparse

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import AsyncConnectionPool


def langgraph_dsn(database_url: str | None = None) -> str:
    """Convert SQLAlchemy async URL to psycopg3 format and force langgraph schema.

    Args:
        database_url: URL in format postgresql+asyncpg://user:pass@host:port/db
                      or None to use DATABASE_URL env var.

    Returns:
        URL in psycopg3 format: postgresql://user:pass@host:port/db?search_path=langgraph

    Raises:
        ValueError: If URL is invalid or not PostgreSQL-based.
    """
    url_str = database_url or os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://youtube:youtube@postgres:5432/youtube_automation",
    )

    parsed = urlparse(url_str)

    # Validate URL scheme
    if parsed.scheme not in ("postgresql", "postgresql+asyncpg", "postgres", "postgres+asyncpg"):
        raise ValueError(
            f"Invalid database URL scheme '{parsed.scheme}'. "
            "Expected 'postgresql' or 'postgresql+asyncpg'."
        )

    # Build psycopg3 URL
    psycopg_scheme = "postgresql"
    psycopg_parsed = ParseResult(
        scheme=psycopg_scheme,
        netloc=parsed.netloc,
        path=parsed.path,
        params="",
        query="search_path=langgraph",
        fragment="",
    )

    return urlunparse(psycopg_parsed)


@asynccontextmanager
async def build_checkpointer(
    database_url: str | None = None,
    checkpointer_type: str | None = None,
) -> AsyncIterator[BaseCheckpointSaver]:
    """Build and yield a checkpoint saver (Postgres or in-memory).

    Reads WORKFLOW_CHECKPOINTER env var (default 'memory'):
    - 'memory': Returns MemorySaver (no Postgres required, useful for tests)
    - 'postgres': Returns PostgresSaver with AsyncConnectionPool,
                   automatically calls .setup() to create internal tables

    PostgresSaver has both sync (put, get) and async (aput, aget) methods.
    When used with AsyncConnectionPool, the async methods should be preferred.

    Args:
        database_url: Override DATABASE_URL env var. If using postgres saver,
                      will be converted from SQLAlchemy to psycopg3 format.
        checkpointer_type: Override WORKFLOW_CHECKPOINTER env var.

    Yields:
        Initialized BaseCheckpointSaver instance (MemorySaver or PostgresSaver).

    Example:
        >>> async with build_checkpointer() as saver:
        ...     # Use async methods with PostgresSaver
        ...     await saver.aput(namespace, channel_id, values)
        ...     checkpoint = await saver.aget(namespace, channel_id)
    """
    saver_type = checkpointer_type or os.getenv("WORKFLOW_CHECKPOINTER", "memory")

    if saver_type == "memory":
        # In-memory saver: no setup needed, works without Postgres
        yield MemorySaver()
    elif saver_type == "postgres":
        # Postgres saver with async connection pool
        dsn = langgraph_dsn(database_url)
        # Create AsyncConnectionPool
        pool = AsyncConnectionPool(conninfo=dsn)
        await pool.open()
        try:
            saver = PostgresSaver(conn=pool)
            # Create internal LangGraph tables in 'langgraph' schema
            saver.setup()
            yield saver
        finally:
            # Close the connection pool
            await pool.close()
    else:
        raise ValueError(
            f"Invalid WORKFLOW_CHECKPOINTER value: '{saver_type}'. "
            "Use 'memory' or 'postgres'."
        )
