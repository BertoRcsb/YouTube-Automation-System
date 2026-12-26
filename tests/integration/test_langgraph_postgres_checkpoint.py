"""Exercise durable checkpoints against the dedicated real test PostgreSQL."""

import os
from typing import TypedDict
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg import AsyncConnection

from src.infrastructure.persistence.langgraph_checkpointer import build_checkpointer, langgraph_dsn
from tests.database_urls import validate_test_database_url

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


class CounterState(TypedDict):
    count: int


def increment(state: CounterState) -> CounterState:
    return {"count": state["count"] + 1}


async def test_async_checkpoint_roundtrip_after_reconnect():
    # No fallback to production and no auto-discovery of nearby databases.
    database_url = validate_test_database_url(os.environ["DATABASE_TEST_URL"], "DATABASE_TEST_URL")
    thread_id = f"ci-checkpoint-{uuid4()}"
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

    builder = StateGraph(CounterState)
    builder.add_node("increment", increment)
    builder.add_edge(START, "increment")
    builder.add_edge("increment", END)

    async with build_checkpointer(database_url, "postgres") as saver:
        assert isinstance(saver, AsyncPostgresSaver)
        graph = builder.compile(checkpointer=saver)
        assert (await graph.ainvoke({"count": 41}, config))["count"] == 42

    # New connection and saver, proving persistence rather than memory caching.
    async with build_checkpointer(database_url, "postgres") as reopened:
        assert isinstance(reopened, AsyncPostgresSaver)
        graph = builder.compile(checkpointer=reopened)
        state = await graph.aget_state(config)
        assert state.values["count"] == 42
        async with await AsyncConnection.connect(langgraph_dsn(database_url)) as conn:
            row = await (
                await conn.execute(
                    "SELECT count(*) FROM langgraph.checkpoints WHERE thread_id = %s", (thread_id,)
                )
            ).fetchone()
            assert row is not None and row[0] > 0
        await reopened.adelete_thread(thread_id)
