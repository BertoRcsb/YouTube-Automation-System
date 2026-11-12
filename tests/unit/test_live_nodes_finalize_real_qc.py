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
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

import subprocess
from typing import Any

from src.application.graphs.nodes import live_nodes
from src.application.graphs.nodes.live_nodes import node_finalize, node_render
from src.application.graphs.state import RunState
from src.application.services.shorts_renderer import ShortsRenderer
from src.infrastructure.video.ffprobe import VideoProbeResult

import sys

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import (  # noqa: E402
    _pipeline,
    _source,
    _markers,
    _research,
    _ready_inputs,
    _probe,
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


def test_node_finalize_never_fabricates_render_qc_without_a_real_artifact(tmp_path: Path) -> None:
    """With renders on disk but no render_qc.*.json artifact, render_qc must be empty."""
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

    captured: dict = {}

    def fake_build_ready_for_review(**kwargs):
        captured.update(kwargs)
        return {"status": "NO_ELIGIBLE_CANDIDATE", "approved_count": 0, "payload_sha256": ""}

    from unittest import mock
    from src.application.services.live_shorts_pipeline import LiveShortsPipeline

    with mock.patch.object(
        LiveShortsPipeline, "build_ready_for_review", wraps=fake_build_ready_for_review
    ):
        asyncio.run(
            node_finalize(
                _state(
                    pipeline,
                    source_doc,
                    source_path,
                    rendered_candidate_ids=["candidate-1"],
                )
            )
        )

    assert captured["render_qc"] == [], (
        "render_qc must be empty, never fabricated, when no real QC artifact exists on disk"
    )


def test_node_finalize_loads_real_audited_render_qc_when_present(tmp_path: Path) -> None:
    """render_qc.audited.v2.json, if present, is loaded verbatim (preferred over generated)."""
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    source_doc = pipeline.capture(source_path)
    markers = _markers(tmp_path)
    pipeline.analyze(markers, research_evidence=_research())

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
    (pipeline.workspace / "render_qc.audited.v2.json").write_text(
        json.dumps({"render_qc": [real_qc_record]})
    )

    captured: dict = {}

    def fake_build_ready_for_review(**kwargs):
        captured.update(kwargs)
        return {"status": "NO_ELIGIBLE_CANDIDATE", "approved_count": 0, "payload_sha256": ""}

    from unittest import mock
    from src.application.services.live_shorts_pipeline import LiveShortsPipeline

    with mock.patch.object(
        LiveShortsPipeline, "build_ready_for_review", wraps=fake_build_ready_for_review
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

    reviews, metadata, render_qc = _ready_inputs(pipeline, source_doc, review_template, approve_count=1)
    candidate_ids = [item["candidate_id"] for item in reviews]

    (pipeline.workspace / "render_qc.generated.json").write_text(
        json.dumps({"render_qc": render_qc})
    )

    # Persist the real review decisions + a human-supplied metadata_override
    # (title/description/cta/related_video_id/tags — all gate-compliant, as a
    # real reviewer would provide) into review_template.json, which is what
    # the graph's node_finalize reads back to build its `metadata` list.
    template_candidates = {c["candidate_id"]: c for c in review_template["candidates"]}
    metadata_by_id = {item["candidate_id"]: item for item in metadata}
    for review in reviews:
        candidate_id = review["candidate_id"]
        decision = dict(review)
        override = dict(metadata_by_id[candidate_id])
        override.pop("candidate_id", None)
        decision["metadata_override"] = override
        template_candidates[candidate_id]["decision"] = decision
    review_template_path = pipeline.workspace / "review_template.json"
    review_template_path.write_text(json.dumps(review_template))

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
    review_template["candidates"][0]["decision"] = {
        "candidate_id": approved_id,
        "approved": True,
        "first_frame_hook_verified": True,
        "critical_hud_clear": True,
        "native_audio_clear": True,
    }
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

    result = asyncio.run(
        node_render(
            _state(pipeline, source_doc, source_path)
        )
    )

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
