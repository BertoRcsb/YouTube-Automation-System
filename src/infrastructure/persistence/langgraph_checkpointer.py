"""LangGraph checkpoint persistence with asynchronous PostgreSQL or memory."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

# Serialize first-time schema and LangGraph migrations across worker processes.
_MIGRATION_LOCK_ID = 6135782930775431


def langgraph_dsn(database_url: str | None = None) -> str:
    """Convert SQLAlchemy's PostgreSQL URL to a validated libpq URI.

    Preserve other connection options (such as SSL), then set the dedicated
    schema as the only explicit search path through libpq's options parameter.
    """
    url_str = database_url or os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://youtube:youtube@postgres:5432/youtube_automation",
    )
    parsed = urlparse(url_str)
    if parsed.scheme not in ("postgresql", "postgresql+asyncpg", "postgres", "postgres+asyncpg"):
        raise ValueError(
            f"Invalid database URL scheme '{parsed.scheme}'. "
            "Expected 'postgresql' or 'postgresql+asyncpg'."
        )

    query = parse_qsl(parsed.query, keep_blank_values=True)
    options = [value for key, value in query if key == "options"]
    if len(options) > 1:
        raise ValueError("Duplicate PostgreSQL options parameter")
    query = [(key, value) for key, value in query if key != "options"]
    # search_path is not itself a valid libpq connection option.
    option = (
        f"{options[0]} -csearch_path=langgraph".strip() if options else "-csearch_path=langgraph"
    )
    query.append(("options", option))
    dsn = urlunparse(
        parsed._replace(scheme="postgresql", query=urlencode(query, quote_via=quote), fragment="")
    )
    conninfo_to_dict(dsn)  # Validate against the driver, without connecting.
    return dsn


@asynccontextmanager
async def build_checkpointer(
    database_url: str | None = None,
    checkpointer_type: str | None = None,
) -> AsyncIterator[BaseCheckpointSaver]:
    """Yield a real async saver; create isolated schema and tables before use."""
    saver_type = checkpointer_type or os.getenv("WORKFLOW_CHECKPOINTER", "memory")

    if saver_type == "memory":
        yield MemorySaver()
    elif saver_type == "postgres":
        dsn = langgraph_dsn(database_url)
        # These connection settings follow AsyncPostgresSaver.from_conn_string:
        # concurrent index migrations need autocommit, and the saver reads dict rows.
        async with await AsyncConnection.connect(
            dsn, autocommit=True, prepare_threshold=0, row_factory=dict_row
        ) as conn:
            await conn.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_LOCK_ID,))
            try:
                cursor = await conn.execute("SELECT to_regnamespace('langgraph') AS schema_name")
                row = await cursor.fetchone()
                if row is None or row["schema_name"] is None:
                    await conn.execute("CREATE SCHEMA langgraph")
                saver = AsyncPostgresSaver(conn=conn)
                await saver.setup()
            finally:
                await conn.execute("SELECT pg_advisory_unlock(%s)", (_MIGRATION_LOCK_ID,))
            yield saver
    else:
        raise ValueError(
            f"Invalid WORKFLOW_CHECKPOINTER value: '{saver_type}'. Use 'memory' or 'postgres'."
        )
