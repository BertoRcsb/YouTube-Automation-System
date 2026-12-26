"""Test node_render and node_finalize with real review_decisions.json.

Regression tests for a bug where node_render and node_finalize were reading
from the placeholder review_template.json["candidates"][*]["decision"] instead
of the real review_decisions.json that a human produces via
`live-shorts review LIVE_ID --decisions <file>`.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from src.application.graphs.nodes.live_nodes import node_finalize, node_render
from src.application.graphs.state import RunState
from src.application.services.live_shorts_pipeline import LiveShortsPipeline

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import (  # noqa: E402
    _markers,
    _pipeline,
    _research,
    _source,
)

pytestmark = pytest.mark.unit


def _state(pipeline, source_doc, source_path, **overrides) -> RunState:
    base: RunState = {
        "run_id": "test",
        "live_id": pipeline.live_id,
        "video_id": "",
        "youtube_video_id": "",
        "source_path": str(source_path.resolve()),
        "source_sha256": source_doc["sha256"],
        "workspace": str(pipeline.workspace),
        "spec_hash": "",
        "current_state": "INGESTED",
        "attempt": 0,
        "research_evidence_path": None,
        "music_licenses_path": None,
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        "last_error": None,
        "approval": None,
        "rendered_candidate_ids": [],
    }
    base.update(overrides)
    return base


def test_node_render_blocks_when_review_decisions_missing(tmp_path: Path) -> None:
    """node_render must block (not raise) when review_decisions.json is missing."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

    result = asyncio.run(
        node_render(
            _state(
                pipeline,
                source_doc,
                source_path,
                eligible_candidate_ids=["candidate-1"],
            )
        )
    )

    assert result.get("blockers"), (
        "node_render must add a blocker when review_decisions.json is missing"
    )
    assert any("REVIEW_DECISIONS_MISSING" in blocker for blocker in result["blockers"])
    assert result.get("rendered_candidate_ids", []) == []


def test_node_finalize_blocks_when_review_decisions_missing(tmp_path: Path) -> None:
    """node_finalize must block (not raise) when review_decisions.json is missing."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

    result = asyncio.run(node_finalize(_state(pipeline, source_doc, source_path)))

    assert result.get("blockers"), (
        "node_finalize must add a blocker when review_decisions.json is missing"
    )
    assert any("REVIEW_DECISIONS_MISSING" in blocker for blocker in result["blockers"])
    assert "ready_for_review_path" not in result


def test_node_finalize_uses_reviews_from_review_decisions_json(tmp_path: Path) -> None:
    """node_finalize must pass the reviews list from review_decisions.json directly
    to build_ready_for_review, not from the placeholder in review_template.json."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

    # Set up review_decisions.json with approved review
    decisions = {
        "schema_version": 2,
        "live_id": pipeline.live_id,
        "reviews": [
            {
                "candidate_id": "candidate-1",
                "approved": True,
                "visual_reviewed": True,
                "source_full_playback_completed": True,
                "storyboard_approved": True,
                "visual_notes": "Perfect",
                "rejection_reasons": [],
            }
        ],
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False), encoding="utf-8"
    )
    from src.application.graphs.nodes.live_nodes import _sha256_file

    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps(
            {
                "render_qc": [],
                "review_decisions_sha256": _sha256_file(
                    pipeline.workspace / "review_decisions.json"
                ),
            }
        )
    )
    from src.application.graphs.nodes.live_nodes import _sha256_file

    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps(
            {
                "review_decisions_sha256": _sha256_file(
                    pipeline.workspace / "review_decisions.json"
                ),
                "render_qc": [],
            }
        )
    )

    # Capture what build_ready_for_review is called with
    captured: dict[str, Any] = {}

    def fake_build_ready_for_review(self, **kwargs):
        captured.update(kwargs)
        return {"status": "READY", "payload_sha256": "fake_hash"}

    with mock.patch.object(
        LiveShortsPipeline, "build_ready_for_review", fake_build_ready_for_review
    ):
        asyncio.run(node_finalize(_state(pipeline, source_doc, source_path)))

    # Verify that the reviews passed to build_ready_for_review came from
    # review_decisions.json, not from the placeholder
    assert captured["reviews"], "reviews must not be empty"
    reviews_list = captured["reviews"]
    assert len(reviews_list) >= 1

    # Check that the approval flags match what we set in review_decisions.json
    candidate_1_review = next(
        (r for r in reviews_list if r.get("candidate_id") == "candidate-1"),
        None,
    )
    if candidate_1_review:
        assert candidate_1_review.get("approved") is True
        assert candidate_1_review.get("visual_reviewed") is True
