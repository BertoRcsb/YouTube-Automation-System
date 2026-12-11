"""Test in-memory checkpoint saver without Postgres dependency.

Tests that the memory checkpointer works correctly without requiring
a running Postgres instance. This is essential for CI/CD environments
where Postgres may not be available.
"""

import pytest

from langgraph.checkpoint.memory import MemorySaver
from src.infrastructure.persistence.langgraph_checkpointer import (
    build_checkpointer,
)


class TestMemoryCheckpointer:
    """Test MemorySaver functionality through build_checkpointer."""

    @pytest.mark.asyncio
    async def test_memory_checkpointer_no_postgres_required(self):
        """Memory checkpointer works without Postgres running."""
        # This test should pass even without a database
        async with build_checkpointer(checkpointer_type="memory") as saver:
            assert saver is not None
            assert isinstance(saver, MemorySaver)
            assert hasattr(saver, "put")
            assert hasattr(saver, "get")
            assert hasattr(saver, "list")

    @pytest.mark.asyncio
    async def test_memory_saver_has_sync_methods(self):
        """Memory saver has all required checkpoint methods."""
        async with build_checkpointer(checkpointer_type="memory") as saver:
            # Verify the saver has the BaseCheckpointSaver interface
            assert callable(getattr(saver, "put", None))
            assert callable(getattr(saver, "get", None))
            assert callable(getattr(saver, "list", None))
            # MemorySaver might not have all async methods
            # but that's OK - the important thing is it works with LangGraph

    @pytest.mark.asyncio
    async def test_default_checkpointer_is_memory(self):
        """Default WORKFLOW_CHECKPOINTER is memory when env var not set."""
        # Don't set WORKFLOW_CHECKPOINTER, should default to memory
        async with build_checkpointer(checkpointer_type=None) as saver:
            # Should get MemorySaver without error
            assert isinstance(saver, MemorySaver)

    @pytest.mark.asyncio
    async def test_memory_checkpointer_multiple_contexts_are_isolated(self):
        """Each memory checkpointer context gets a new saver instance."""
        # First context
        saver1 = None
        async with build_checkpointer(checkpointer_type="memory") as s1:
            saver1 = s1
            assert isinstance(saver1, MemorySaver)

        # Second context - should be a different instance
        saver2 = None
        async with build_checkpointer(checkpointer_type="memory") as s2:
            saver2 = s2
            assert isinstance(saver2, MemorySaver)

        # They should be different objects
        assert saver1 is not saver2

    @pytest.mark.asyncio
    async def test_invalid_checkpointer_type_raises_error(self):
        """Invalid checkpointer type raises ValueError."""
        with pytest.raises(ValueError, match="Invalid WORKFLOW_CHECKPOINTER"):
            async with build_checkpointer(checkpointer_type="invalid_type"):
                pass

    @pytest.mark.asyncio
    async def test_memory_checkpointer_env_var_override(self, monkeypatch):
        """WORKFLOW_CHECKPOINTER env var can be set to 'memory'."""
        monkeypatch.setenv("WORKFLOW_CHECKPOINTER", "memory")
        async with build_checkpointer() as saver:
            assert isinstance(saver, MemorySaver)
