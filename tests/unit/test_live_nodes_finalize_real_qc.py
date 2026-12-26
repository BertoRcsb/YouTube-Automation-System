"""T05 — node_finalize must load real render QC, never fabricate it.

Regression test for a bug diagnosed in 00_LEIA_PRIMEIRO_PLANO_MESTRE.md: the
LangGraph `node_finalize` used to hardcode `"passed": True` and a full block
of fabricated QC flags (first_frame_hook_verified, critical_hud_clear, ...)
for any candidate with a render file on disk, regardless of whether those
checks were ever actually performed. It now must load the real artifact
written by the CLI's render/audit_render commands instead.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.application.graphs.nodes import live_nodes
from src.application.graphs.nodes.live_nodes import node_audit_render, node_finalize, node_render
from src.application.graphs.state import RunState
from src.application.services.shorts_renderer import ShortsRenderer
from src.infrastructure.video.ffprobe import VideoProbeResult

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import (  # noqa: E402
    _markers,
    _pipeline,
    _probe,
    _ready_inputs,
    _research,
    _source,
)

pytestmark = pytest.mark.unit


def test_node_audit_render_persists_measured_and_hashed_audit_qc(
    tmp_path: Path, monkeypatch
) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, _metadata, qc_records = _ready_inputs(pipeline, source_doc, template, approve_count=1)
    candidate_id = reviews[0]["candidate_id"]
    for review in reviews:
        review.update(
            {
                "first_frame_hook_verified": True,
                "critical_hud_clear": True,
                "native_audio_clear": True,
            }
        )
    decisions_path = pipeline.workspace / "review_decisions.json"
    decisions_path.write_text(json.dumps({"reviews": reviews}))
    render_path = pipeline.workspace / "renders" / f"{candidate_id}.mp4"
    render_path.parent.mkdir(parents=True, exist_ok=True)
    render_path.write_bytes(b"render")
    (pipeline.workspace / "render_qc.generated.json").write_text(
        json.dumps(
            {
                "render_qc": [
                    {
                        **qc_records[0],
                        "render_sha256": hashlib.sha256(b"render").hexdigest(),
                        "source_sha256": source_doc["sha256"],
                        "candidate_interval_seconds": {
                            "start": next(
                                item["start"]
                                for item in template["candidates"]
                                if item["candidate_id"] == candidate_id
                            ),
                            "end": next(
                                item["end"]
                                for item in template["candidates"]
                                if item["candidate_id"] == candidate_id
                            ),
                        },
                    }
                ]
            }
        )
    )

    comparisons = [
        {
            "type": beat,
            "source_frame_path": f"{beat}-source.jpg",
            "render_frame_path": f"{beat}-render.jpg",
            "source_frame_sha256": f"{beat}-source",
            "render_frame_sha256": f"{beat}-render",
        }
        for beat in ("hook", "climax", "payoff")
    ]

    class Evidence:
        def compare_candidate(self, **_kwargs):
            return comparisons

    class Measurement:
        acceptable = True

        def as_dict(self):
            return {"measured": True}

    monkeypatch.setattr(live_nodes, "ShortsVisualEvidence", Evidence)
    monkeypatch.setattr(live_nodes, "measure_sharpness", lambda *_args: Measurement())
    monkeypatch.setattr(live_nodes, "measure_audio", lambda *_args: Measurement())

    result = asyncio.run(node_audit_render(_state(pipeline, source_doc, source_path)))
    assert result["audited_candidate_ids"] == [candidate_id], result
    audited = json.loads((pipeline.workspace / "render_qc.audited.v2.json").read_text())
    record = audited["render_qc"][0]
    assert result["audited_candidate_ids"] == [candidate_id]
    assert record["passed"] is True
    assert record["comparison_frames"] == comparisons
    assert record["sharpness_measurement"] == {"measured": True}
    assert record["audio_measurement"] == {"measured": True}
    assert audited["review_decisions_sha256"]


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


def test_node_finalize_never_fabricates_render_qc_without_a_real_artifact(tmp_path: Path) -> None:
    """A render without an audited artifact must block finalization."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

    # Simulate a render existing on disk (as the old buggy code checked for),
    # but WITHOUT any render_qc.generated.json / render_qc.audited.v2.json.
    renders_dir = pipeline.workspace / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    (renders_dir / "candidate-1.mp4").write_bytes(b"fake render bytes")

    # Provide review_decisions.json (required by the fixed node_finalize)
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
                "visual_notes": "Test",
                "rejection_reasons": [],
            }
        ],
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False), encoding="utf-8"
    )

    captured: dict = {}

    def fake_build_ready_for_review(self, **kwargs):
        captured.update(kwargs)
        return {"status": "NO_ELIGIBLE_CANDIDATE", "approved_count": 0, "payload_sha256": ""}

    from unittest import mock

    from src.application.services.live_shorts_pipeline import LiveShortsPipeline

    with mock.patch.object(
        LiveShortsPipeline, "build_ready_for_review", fake_build_ready_for_review
    ):
        result = asyncio.run(
            node_finalize(
                _state(
                    pipeline,
                    source_doc,
                    source_path,
                    rendered_candidate_ids=["candidate-1"],
                )
            )
        )

    assert "RENDER_AUDIT_MISSING" in result["blockers"][0]
    assert not captured


def test_node_finalize_loads_real_audited_render_qc_when_present(tmp_path: Path) -> None:
    """render_qc.audited.v2.json, if present, is loaded verbatim (preferred over generated)."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

    # Provide review_decisions.json (required by the fixed node_finalize)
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
                "visual_notes": "Test",
                "rejection_reasons": [],
            }
        ],
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False), encoding="utf-8"
    )

    real_qc_record = {
        "candidate_id": "candidate-1",
        "passed": False,
        "first_frame_hook_verified": False,
        "critical_hud_clear": True,
        "native_audio_clear": True,
    }
    (pipeline.workspace / "render_qc.generated.json").write_text(
        json.dumps({"render_qc": [{"candidate_id": "candidate-1", "passed": True}]})
    )
    from src.application.graphs.nodes.live_nodes import _sha256_file

    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps(
            {
                "render_qc": [real_qc_record],
                "review_decisions_sha256": _sha256_file(
                    pipeline.workspace / "review_decisions.json"
                ),
            }
        )
    )

    captured: dict = {}

    def fake_build_ready_for_review(self, **kwargs):
        captured.update(kwargs)
        return {"status": "NO_ELIGIBLE_CANDIDATE", "approved_count": 0, "payload_sha256": ""}

    from unittest import mock

    from src.application.services.live_shorts_pipeline import LiveShortsPipeline

    with mock.patch.object(
        LiveShortsPipeline, "build_ready_for_review", fake_build_ready_for_review
    ):
        asyncio.run(node_finalize(_state(pipeline, source_doc, source_path)))

    assert captured["render_qc"] == [real_qc_record], (
        "node_finalize must load the real audited render_qc artifact verbatim, "
        "preferring render_qc.audited.v2.json over render_qc.generated.json"
    )


def test_node_finalize_end_to_end_reaches_ready_for_review_with_real_gates(tmp_path: Path) -> None:
    """T05 gate: a full local run (no mocking of build_ready_for_review) with a
    genuinely eligible, reviewed, rendered candidate reaches READY_FOR_REVIEW
    through the graph's node_finalize — proving the render_qc fix integrates
    with the pipeline's real fail-closed gates end to end, with no invented
    facts and no remote write.
    """
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    review_template = pipeline.analyze(
        _markers(tmp_path),
        research_evidence=_research(captured_at=datetime.now(UTC).isoformat()),
    )

    reviews, metadata, render_qc = _ready_inputs(
        pipeline, source_doc, review_template, approve_count=1
    )
    candidate_ids = [item["candidate_id"] for item in reviews]

    # Persist the real review decisions + a human-supplied metadata_override
    # (title/description/cta/related_video_id/tags — all gate-compliant, as a
    # real reviewer would provide) into review_decisions.json, which is what
    # the graph's node_finalize now reads to build its `metadata` list.
    template_candidates = {c["candidate_id"]: c for c in review_template["candidates"]}
    metadata_by_id = {item["candidate_id"]: item for item in metadata}
    decisions_list = []
    for review in reviews:
        candidate_id = review["candidate_id"]
        decision = dict(review)
        override = dict(metadata_by_id[candidate_id])
        override.pop("candidate_id", None)
        decision["metadata_override"] = override
        decisions_list.append(decision)
        # Also keep old review_template.json for compatibility with other nodes
        template_candidates[candidate_id]["decision"] = decision

    review_template_path = pipeline.workspace / "review_template.json"
    review_template_path.write_text(json.dumps(review_template))

    # Write review_decisions.json with the metadata_override (required by fixed node_finalize)
    decisions_doc = {
        "schema_version": 2,
        "live_id": pipeline.live_id,
        "reviews": decisions_list,
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions_doc, ensure_ascii=False), encoding="utf-8"
    )
    from src.application.graphs.nodes.live_nodes import _sha256_file

    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps(
            {
                "render_qc": render_qc,
                "review_decisions_sha256": _sha256_file(
                    pipeline.workspace / "review_decisions.json"
                ),
            }
        )
    )

    result = asyncio.run(
        node_finalize(
            _state(
                pipeline,
                source_doc,
                source_path,
                rendered_candidate_ids=candidate_ids,
            )
        )
    )

    assert "ready_for_review_path" in result, result
    report = json.loads(Path(result["ready_for_review_path"]).read_text())
    assert report["status"] == "READY_FOR_REVIEW"
    assert report["approved_count"] == 1
    assert report["remote_writes_performed"] is False
    assert report["publication_authorized"] is False


def test_node_render_executes_real_ffmpeg_and_writes_truthful_qc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T05: node_render must actually render (no permanent dry-run) and
    write render_qc.generated.json from REAL measured probe values, never
    fabricated flags.
    """
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    review_template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())

    eligible = [c for c in review_template["candidates"] if c["eligible"]]
    approved_id = eligible[0]["candidate_id"]

    # Write review_decisions.json (required by fixed node_render)
    decisions = {
        "schema_version": 2,
        "live_id": pipeline.live_id,
        "reviews": [
            {
                "candidate_id": approved_id,
                "approved": True,
                "visual_reviewed": True,
                "source_full_playback_completed": True,
                "storyboard_approved": True,
                "visual_notes": "Test",
                "rejection_reasons": [],
                "first_frame_hook_verified": True,
                "critical_hud_clear": True,
                "native_audio_clear": True,
            }
        ],
    }
    (pipeline.workspace / "review_decisions.json").write_text(
        json.dumps(decisions, ensure_ascii=False), encoding="utf-8"
    )

    # Keep review_template for other nodes
    review_template["candidates"][0]["decision"] = decisions["reviews"][0]
    (pipeline.workspace / "review_template.json").write_text(json.dumps(review_template))

    def fake_probe(path: str) -> VideoProbeResult:
        if Path(path).resolve() == source_path.resolve():
            return _probe()
        return _probe(width=1080, height=1920, duration=20.0)

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        Path(command[-1]).write_bytes(b"rendered-short")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(
        live_nodes,
        "_make_renderer",
        lambda: ShortsRenderer(runner=fake_runner, probe=fake_probe),
    )

    result = asyncio.run(node_render(_state(pipeline, source_doc, source_path)))

    assert result["rendered_candidate_ids"] == [approved_id]
    assert result["blockers"] == []

    qc_path = pipeline.workspace / "render_qc.generated.json"
    assert qc_path.exists()
    qc_doc = json.loads(qc_path.read_text())
    assert qc_doc["remote_writes"] == 0
    assert len(qc_doc["render_qc"]) == 1
    qc = qc_doc["render_qc"][0]
    assert qc["candidate_id"] == approved_id
    assert qc["width"] == 1080
    assert qc["height"] == 1920
    assert qc["passed"] is True
    assert qc["upscaled"] is False
    assert len(qc["render_sha256"]) == 64
    render_path = pipeline.workspace / "renders" / f"{approved_id}.mp4"
    assert render_path.read_bytes() == b"rendered-short"
