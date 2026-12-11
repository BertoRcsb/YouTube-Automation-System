"""T1 — node_review: loads real human review decisions and never silently
treats an un-reviewed candidate as reviewed.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from src.application.graphs.nodes.live_nodes import node_review
from src.application.graphs.state import RunState

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import _pipeline, _source  # noqa: E402

pytestmark = pytest.mark.unit


def _state(pipeline, source_path: Path) -> RunState:
    return {
        "live_id": pipeline.live_id,
        "source_path": str(source_path.resolve()),
        "workspace": str(pipeline.workspace),
    }  # type: ignore[typeddict-item]


def test_node_review_blocks_when_no_decisions_file_exists(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)

    result = asyncio.run(node_review(_state(pipeline, source_path)))

    automated = json.loads(
        (pipeline.workspace / "automated_media_review.json").read_text(encoding="utf-8")
    )
    assert automated["review_type"] == "machine_verification_only"
    assert automated["human_review_performed"] is False
    assert result["automated_review_path"].endswith("automated_media_review.json")
    assert result.get("blockers"), (
        "node_review must never silently proceed when no human review decisions "
        "have been recorded for this live"
    )
    assert any("REVIEW_DECISIONS_MISSING" in blocker for blocker in result["blockers"])
    assert "reviewed_candidate_ids" not in result
    assert "review_decisions_sha256" not in result


def test_node_review_loads_real_decisions_when_present(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)
    decisions = {
        "schema_version": 2,
        "live_id": pipeline.live_id,
        "reviews": [
            {
                "candidate_id": "short-abc123",
                "approved": True,
                "visual_reviewed": True,
                "source_full_playback_completed": True,
                "storyboard_approved": True,
                "visual_notes": "Conferido quadro a quadro contra a fonte",
                "rejection_reasons": [],
            }
        ],
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False), encoding="utf-8"
    )

    result = asyncio.run(node_review(_state(pipeline, source_path)))

    assert result.get("blockers", []) == []
    assert result["reviewed_candidate_ids"] == ["short-abc123"]
    assert len(result["review_decisions_sha256"]) == 64


def test_graph_stops_after_review_blocker_instead_of_rendering() -> None:
    from src.application.graphs.live_graph import _route_after_review

    assert _route_after_review({"blockers": ["AUTOMATED_MEDIA_EVIDENCE_FAILED:c1"]}) == "blocked"
    assert _route_after_review({"blockers": []}) == "render"
