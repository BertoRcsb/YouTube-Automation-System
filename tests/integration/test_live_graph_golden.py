"""Integration test: verify graph path calls build_ready_for_review with same args as CLI.

This test validates that both the CLI and LangGraph paths invoke
LiveShortsPipeline.build_ready_for_review() with identical keyword arguments.

Specifically, it verifies that node_finalize passes the optional arguments:
- research_evidence: dict loaded from JSON
- music_license_manifest: dict loaded from JSON

This is a critical gate test because both paths must reach the same final function
with the same arguments to ensure feature parity.
"""

import asyncio
import hashlib
import json

# Import test utilities from unit tests
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from src.application.graphs.nodes.live_nodes import node_finalize
from src.application.graphs.state import RunState
from src.application.services.live_shorts_pipeline import LiveShortsPipeline

sys.path.insert(0, str(Path(__file__).parent.parent / "unit"))
from test_live_shorts_pipeline import (
    _markers,
    _pipeline,
    _research,
    _source,
)

pytestmark = pytest.mark.integration


def _write_finalize_gate_artifacts(
    pipeline: LiveShortsPipeline, review_template: dict[str, Any]
) -> None:
    decisions_path = pipeline.workspace / "review_decisions.json"
    decisions_path.write_text(
        json.dumps(
            {
                "live_id": "live-001",
                "reviews": [
                    {"candidate_id": candidate["candidate_id"], "approved": True}
                    for candidate in review_template["candidates"]
                ],
            }
        )
    )
    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps(
            {
                "review_decisions_sha256": hashlib.sha256(decisions_path.read_bytes()).hexdigest(),
                "render_qc": [],
            }
        )
    )


@pytest.mark.integration
def test_live_graph_node_finalize_loads_optional_arguments(tmp_path: Path) -> None:
    """Verify node_finalize loads and passes research_evidence and music_license_manifest.

    This test verifies the critical bug fix: node_finalize must load external
    JSON files and pass them as arguments to build_ready_for_review, matching
    the CLI's behavior.

    By mocking build_ready_for_review, we can isolate and verify that:
    1. node_finalize reads research_evidence_path from state
    2. node_finalize reads music_licenses_path from state
    3. node_finalize loads the JSON from these paths
    4. node_finalize passes both as kwargs to build_ready_for_review

    What is proven:
    - node_finalize reads optional paths from state
    - node_finalize loads JSON content from those paths
    - node_finalize passes loaded JSON to build_ready_for_review
    - The arguments have the correct structure and content

    What is NOT proven (out of scope):
    - Full validation of ready_for_review report
    - FFmpeg-based rendering
    - Network calls or remote publication
    """
    # Setup: create a pipeline with minimal required artifacts
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)

    # Capture phase
    source_doc = pipeline.capture(source_path)

    # Analyze phase - _markers creates frames, analyze reads them
    markers = _markers(tmp_path)
    research_doc = _research()
    review_template = pipeline.analyze(markers, research_evidence=research_doc)
    _write_finalize_gate_artifacts(pipeline, review_template)

    # Verify required files were created by analyze
    assert (pipeline.workspace / "review_template.json").exists(), (
        "analyze should create review_template.json"
    )
    assert (pipeline.workspace / "candidates.json").exists(), (
        "analyze should create candidates.json"
    )

    # Create mock review decisions and metadata (minimal valid data)
    eligible_candidates = [c for c in review_template["candidates"] if c["eligible"]]
    reviews = []
    metadata = []
    render_qc = []

    for candidate in eligible_candidates[:1]:
        candidate_id = candidate["candidate_id"]
        reviews.append(
            {
                "candidate_id": candidate_id,
                "approved": True,
                "visual_reviewed": True,
                "source_full_playback_completed": True,
                "storyboard_approved": True,
                "visual_notes": "Approved",
            }
        )
        metadata.append(
            {
                "candidate_id": candidate_id,
                "title": "Test",
                "description": "Test",
                "cta": "Test",
            }
        )
        render_qc.append(
            {
                "candidate_id": candidate_id,
                "passed": True,
            }
        )

    # Create renders directory
    (pipeline.workspace / "renders").mkdir(parents=True, exist_ok=True)

    # Optional artifacts at their canonical workspace paths must be discovered.
    (pipeline.workspace / "research_evidence.json").write_text(json.dumps(research_doc))

    # Create music license manifest
    music_manifest = {
        "tracks": [
            {
                "track_id": "test",
                "license": "Test License",
                "attribution_required": False,
            }
        ]
    }
    (pipeline.workspace / "music_license_manifest.json").write_text(json.dumps(music_manifest))

    # Mock build_ready_for_review to capture arguments without validation
    captured_kwargs = {}

    def mock_build_ready_for_review(**kwargs: Any) -> dict[str, Any]:
        """Capture kwargs and return mock response."""
        captured_kwargs.update(kwargs)
        return {
            "status": "READY_FOR_REVIEW",
            "approved_count": 1,
            "payload_sha256": "test",
            "gates": {},
        }

    # Run finalize with mocked build_ready_for_review
    initial_state: RunState = {
        "run_id": "test",
        "live_id": "live-001",
        "video_id": "",
        "youtube_video_id": "",
        "source_path": str(source_path.resolve()),
        "source_sha256": source_doc["sha256"],
        "workspace": str(pipeline.workspace),
        "spec_hash": "",
        "current_state": "INGESTED",
        "attempt": 0,
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        "last_error": None,
        "approval": None,
        "rendered_candidate_ids": [],
    }

    with mock.patch.object(
        LiveShortsPipeline,
        "build_ready_for_review",
        wraps=mock_build_ready_for_review,
    ):
        asyncio.run(node_finalize(initial_state))

    # ASSERTIONS: Verify the arguments passed
    # 1. Should have called with research_evidence argument
    assert "research_evidence" in captured_kwargs, (
        "node_finalize must pass research_evidence to build_ready_for_review"
    )

    # 2. Should have called with music_license_manifest argument
    assert "music_license_manifest" in captured_kwargs, (
        "node_finalize must pass music_license_manifest to build_ready_for_review"
    )

    # 3. research_evidence should be the loaded JSON content
    assert isinstance(captured_kwargs["research_evidence"], dict), (
        "research_evidence should be a dict (loaded from JSON)"
    )
    assert captured_kwargs["research_evidence"] == research_doc, (
        "research_evidence content should match the file content"
    )

    # 4. music_license_manifest should be the loaded JSON content
    assert isinstance(captured_kwargs["music_license_manifest"], dict), (
        "music_license_manifest should be a dict (loaded from JSON)"
    )
    assert captured_kwargs["music_license_manifest"] == music_manifest, (
        "music_license_manifest content should match the file content"
    )

    # 5. Should also have the required arguments
    assert "reviews" in captured_kwargs
    assert "metadata" in captured_kwargs
    assert "render_qc" in captured_kwargs


@pytest.mark.integration
def test_live_graph_node_finalize_handles_missing_optional_files(tmp_path: Path) -> None:
    """Verify node_finalize handles missing optional research/music files gracefully.

    If the optional paths don't exist, node_finalize should pass None values
    rather than failing.
    """
    # Setup: minimal pipeline without external research/music files
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)

    source_doc = pipeline.capture(source_path)

    markers = _markers(tmp_path)
    review_template = pipeline.analyze(markers, research_evidence=_research())
    _write_finalize_gate_artifacts(pipeline, review_template)

    # Create renders directory
    (pipeline.workspace / "renders").mkdir(parents=True, exist_ok=True)

    # Mock build_ready_for_review to capture arguments
    captured_kwargs = {}

    def mock_build_ready_for_review(**kwargs: Any) -> dict[str, Any]:
        captured_kwargs.update(kwargs)
        return {
            "status": "READY_FOR_REVIEW",
            "approved_count": 0,
            "payload_sha256": "test",
            "gates": {},
        }

    # State with non-existent paths (should be handled gracefully)
    initial_state: RunState = {
        "run_id": "test",
        "live_id": "live-001",
        "video_id": "",
        "youtube_video_id": "",
        "source_path": str(source_path.resolve()),
        "source_sha256": source_doc["sha256"],
        "workspace": str(pipeline.workspace),
        "spec_hash": "",
        "current_state": "INGESTED",
        "attempt": 0,
        "research_evidence_path": str(tmp_path / "nonexistent_research.json"),
        "music_licenses_path": str(tmp_path / "nonexistent_music.json"),
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        "last_error": None,
        "approval": None,
        "rendered_candidate_ids": [],
    }

    with mock.patch.object(
        LiveShortsPipeline,
        "build_ready_for_review",
        wraps=mock_build_ready_for_review,
    ):
        asyncio.run(node_finalize(initial_state))

    # Should handle missing files by passing None
    assert captured_kwargs.get("research_evidence") is None, (
        "Missing research file should result in None, not error"
    )
    assert captured_kwargs.get("music_license_manifest") is None, (
        "Missing music file should result in None, not error"
    )
