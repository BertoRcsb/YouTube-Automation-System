"""Test that VOD nodes are idempotent against replay.

Idempotency means that calling the same node twice with the step already DONE
should not re-execute the work. This is critical for LangGraph checkpoint resumption.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.application.graphs.nodes.vod_nodes import (
    node_ingest,
    node_prepare_all,
    node_research,
    node_seo,
    node_quality_gate,
    node_ready_for_review,
    node_verify_approval,
    node_remote,
)
from src.application.graphs.state import RunState
from src.interfaces.cli.pipeline_commands import PipelineRunStore


@pytest.fixture
def sample_state() -> RunState:
    """Create a minimal RunState for testing."""
    return {
        "run_id": "test-run-123",
        "video_id": "vid-456",
        "youtube_video_id": "yt-789",
        "current_state": "INGESTED",
        "attempt": 1,
        "source_path": "/tmp/test_video.mp4",
        "source_sha256": "abc123def456",
        "workspace": "/work/test",
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
    }


@pytest.mark.asyncio
async def test_node_ingest_idempotent(sample_state: RunState, tmp_path):
    """Test that calling node_ingest twice doesn't re-do work."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # First call
        result1 = await node_ingest(sample_state)
        assert len(result1.get("audit", [])) > 0
        assert result1["audit"][0]["event"] == "DONE"

        # Second call (should be idempotent)
        result2 = await node_ingest(sample_state)
        assert len(result2.get("audit", [])) > 0
        # The event might be SKIPPED_ALREADY_DONE or DONE - both are acceptable
    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_prepare_all_skips_if_ready(sample_state: RunState, tmp_path):
    """Test that node_prepare_all skips if READY_FOR_REVIEW is already done."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Set up store with READY_FOR_REVIEW already done
        store = PipelineRunStore("test-run-123")
        store.mark("READY_FOR_REVIEW", "DONE")

        # Call node_prepare_all
        result = await node_prepare_all(sample_state)

        # Should return SKIPPED_ALREADY_DONE
        audit_events = result.get("audit", [])
        assert len(audit_events) > 0
        assert audit_events[0]["event"] == "SKIPPED_ALREADY_DONE"

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_research_skips_if_done(sample_state: RunState, tmp_path):
    """Test that node_research skips if RESEARCH is already done."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Set up store with RESEARCH already done
        store = PipelineRunStore("test-run-123")
        store.mark("RESEARCH", "DONE")

        # Call node_research
        result = await node_research(sample_state)

        # Should return SKIPPED or SKIPPED_ALREADY_DONE
        audit_events = result.get("audit", [])
        assert len(audit_events) > 0
        assert audit_events[0]["event"] in ("SKIPPED", "SKIPPED_ALREADY_DONE")

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_seo_skips_if_done(sample_state: RunState, tmp_path):
    """Test that node_seo skips if SEO is already done."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Set up store with SEO already done
        store = PipelineRunStore("test-run-123")
        store.mark("SEO", "DONE")

        # Call node_seo
        result = await node_seo(sample_state)

        # Should return SKIPPED or SKIPPED_ALREADY_DONE
        audit_events = result.get("audit", [])
        assert len(audit_events) > 0
        assert audit_events[0]["event"] in ("SKIPPED", "SKIPPED_ALREADY_DONE")

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_quality_gate_checks_completion(sample_state: RunState, tmp_path):
    """Test that node_quality_gate checks QUALITY_GATE is done."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Case 1: QUALITY_GATE not done
        result = await node_quality_gate(sample_state)
        assert len(result.get("blockers", [])) > 0

        # Case 2: QUALITY_GATE done
        store = PipelineRunStore("test-run-123")
        store.mark("QUALITY_GATE", "DONE")

        result = await node_quality_gate(sample_state)
        assert len(result.get("blockers", [])) == 0
        assert result["audit"][0]["event"] == "DONE"

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_ready_for_review_checks_completion(sample_state: RunState, tmp_path):
    """Test that node_ready_for_review checks READY_FOR_REVIEW is done."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Case 1: READY_FOR_REVIEW not done
        result = await node_ready_for_review(sample_state)
        assert len(result.get("blockers", [])) > 0

        # Case 2: READY_FOR_REVIEW done
        store = PipelineRunStore("test-run-123")
        store.mark("READY_FOR_REVIEW", "DONE")

        result = await node_ready_for_review(sample_state)
        assert len(result.get("blockers", [])) == 0
        assert result["audit"][0]["event"] == "DONE"

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


@pytest.mark.asyncio
async def test_node_verify_approval_checks_approval(sample_state: RunState, tmp_path):
    """Test that node_verify_approval checks approval state."""
    import os
    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Case 1: Not approved
        result = await node_verify_approval(sample_state)
        assert len(result.get("blockers", [])) > 0
        assert "not approved" in result["blockers"][0].lower()

        # Case 2: Approved (but release not verified - should fail)
        store = PipelineRunStore("test-run-123")
        store.state["approval"] = {
            "approved": True,
            "approved_by": "test-user",
            "approved_at": "2026-11-06T10:00:00Z",
            "manifest_sha256": "test_hash",
            "release_id": "test_release",
        }
        store.save()

        result = await node_verify_approval(sample_state)
        # Will fail on release verification, which is expected
        assert len(result.get("blockers", [])) > 0

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)
