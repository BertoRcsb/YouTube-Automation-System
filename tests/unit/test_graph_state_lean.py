"""Test that VOD graph execution maintains lean state.

After running the graph with fakes/mocks, the resulting state should only
contain references (paths, IDs, hashes), not payloads (transcripts, frames, etc).
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from src.application.graphs.state import RunState
from tests.unit.test_state_no_payloads import assert_state_is_lean


@pytest.mark.asyncio
async def test_state_remains_lean_after_prepare_nodes(tmp_path):
    """Test that state remains lean after running prepare nodes."""
    import os
    from src.application.graphs.nodes.vod_nodes import (
        node_ingest,
        node_research,
        node_seo,
        node_quality_gate,
    )

    original_storage = os.getenv("STORAGE_PATH")
    try:
        os.environ["STORAGE_PATH"] = str(tmp_path)

        # Create a minimal state
        state: RunState = {
            "run_id": "test-run-lean",
            "video_id": "vid-123",
            "youtube_video_id": "yt-456",
            "current_state": "INGESTED",
            "attempt": 1,
            "source_path": "/tmp/test.mp4",
            "source_sha256": "abc123",
            "workspace": "/work/test",
            "artifact_refs": [],
            "audit": [],
            "provider_calls": [],
            "budget_spent_usd": 0.0,
            "blockers": [],
        }

        # Run node_ingest
        result1 = await node_ingest(state)
        # Merge result into state
        state["audit"].extend(result1.get("audit", []))

        # Check state is still lean
        assert_state_is_lean(state)

        # Run node_research
        result2 = await node_research(state)
        state["audit"].extend(result2.get("audit", []))
        assert_state_is_lean(state)

        # Run node_seo
        result3 = await node_seo(state)
        state["audit"].extend(result3.get("audit", []))
        assert_state_is_lean(state)

        # Run node_quality_gate
        result4 = await node_quality_gate(state)
        state["audit"].extend(result4.get("audit", []))
        if result4.get("blockers"):
            state["blockers"].extend(result4["blockers"])
        assert_state_is_lean(state)

    finally:
        if original_storage:
            os.environ["STORAGE_PATH"] = original_storage
        else:
            os.environ.pop("STORAGE_PATH", None)


def test_sample_state_is_lean():
    """Test that a sample VOD state structure is lean."""
    state: RunState = {
        "run_id": "run-abc123",
        "video_id": "vid-def456",
        "youtube_video_id": "yt-ghi789",
        "live_id": None,
        "spec_hash": "spec_hash_123",
        "current_state": "READY_FOR_REVIEW",
        "attempt": 1,
        "source_path": "/storage/videos/my_video.mp4",
        "source_sha256": "abc123def456789",
        "workspace": "/work/run-abc123",
        "artifact_refs": [
            {
                "artifact_id": "art-001",
                "artifact_type": "THUMBNAIL_RESEARCH",
                "version": 1,
                "sha256": "research_hash_001",
            },
            {
                "artifact_id": "art-002",
                "artifact_type": "RELEASE_MANIFEST",
                "version": 1,
                "sha256": "manifest_hash_002",
            },
        ],
        "audit": [
            {
                "at": "2026-11-06T10:00:00Z",
                "node": "ingest",
                "event": "DONE",
                "detail": None,
            },
            {
                "at": "2026-11-06T10:05:00Z",
                "node": "prepare_all",
                "event": "DONE",
                "detail": None,
            },
            {
                "at": "2026-11-06T10:30:00Z",
                "node": "quality_gate",
                "event": "DONE",
                "detail": None,
            },
        ],
        "provider_calls": [
            {
                "provider": "anthropic",
                "model": "claude-opus-4-1-20250805",
                "input_tokens": 2000,
                "output_tokens": 500,
                "usd": 0.08,
                "category": "thumbnail_research",
            }
        ],
        "budget_spent_usd": 0.08,
        "blockers": [],
        "approval": {
            "approval_id": "appr-123",
            "manifest_sha256": "manifest_hash_002",
            "approved_by": "user-ronan",
            "approved_at": "2026-11-06T10:35:00Z",
        },
    }

    # Should not raise
    assert_state_is_lean(state)


def test_state_with_reasonable_output_references():
    """Test state with output file references (which should be lean)."""
    state: RunState = {
        "run_id": "run-123",
        "video_id": "vid-456",
        "youtube_video_id": "yt-789",
        "current_state": "READY_FOR_REVIEW",
        "attempt": 1,
        "source_path": "/storage/videos/source.mp4",
        "source_sha256": "sha256_of_source",
        "workspace": "/work/run-123",
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        # Additional lean references (paths to artifacts, not the artifacts themselves)
        "spec_hash": "spec_sha256_hash",
        "release_id": "release-uuid",
        "release_manifest_path": "/storage/releases/release-uuid/manifest.json",
        "publication_manifest_sha256": "manifest_sha256_hash",
        "ready_report": "/storage/pipeline_runs/run-123/READY_FOR_REVIEW.md",
        "rendered_file": "/storage/rendered/run-123/final.mp4",
        "final_title": "My Video Title",
        "final_description": "A brief description.",
        "final_tags": ["gaming", "arma", "ps5"],
    }

    # All are lean references (paths, hashes, short strings)
    assert_state_is_lean(state)
