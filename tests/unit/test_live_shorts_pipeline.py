"""Unit tests for the local, evidence-gated live Shorts pipeline."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.application.services.live_shorts_pipeline import (
    LiveShortsPipeline,
    PipelineGateError,
    PipelineState,
)
from src.infrastructure.video.ffprobe import VideoProbeResult

pytestmark = pytest.mark.unit


def _probe(
    *, width: int = 1920, height: int = 1080, fps: float = 60.0, duration: float = 180.0
) -> VideoProbeResult:
    return VideoProbeResult(
        duration_seconds=duration,
        width=width,
        height=height,
        fps=fps,
        codec_video="h264",
        codec_audio="aac",
        bitrate_kbps=8000,
        has_audio=True,
    )


def _pipeline(tmp_path: Path, probe: VideoProbeResult | None = None) -> LiveShortsPipeline:
    result = probe or _probe()
    return LiveShortsPipeline(
        "live-001",
        storage_root=tmp_path / "storage" / "live_capture",
        probe_video=lambda _path: result,
        now=lambda: datetime(2026, 11, 2, 12, 0, tzinfo=UTC),
    )


def _source(tmp_path: Path, content: bytes = b"native live source") -> Path:
    path = tmp_path / "live.mp4"
    path.write_bytes(content)
    return path


def _with_v2_evidence(
    tmp_path: Path,
    marker: dict[str, Any],
    index: int,
    *,
    category: str = "ambush_kill_or_near_death",
    total_score: int = 24,
) -> dict[str, Any]:
    score = 4 if total_score >= 24 else 3
    beats = []
    duration = marker["end"] - marker["start"]
    offsets = (0.5, min(4.0, duration * 0.25), min(10.0, duration * 0.6), duration - 0.5)
    for beat_type, offset in zip(("hook", "escalation", "climax", "payoff"), offsets):
        frame = tmp_path / f"marker-{index}-{beat_type}.jpg"
        frame.write_bytes(f"{index}:{beat_type}".encode())
        beats.append(
            {
                "type": beat_type,
                "timestamp": marker["start"] + offset,
                "observed_description": f"{beat_type} observado no quadro",
                "frame_path": str(frame),
                "frame_sha256": _sha256(frame),
            }
        )
    scores = {
        "clarity": score,
        "hook_strength": score,
        "risk": score,
        "progression": score,
        "payoff": score,
        "final_legibility": score,
    }
    return {
        **marker,
        "visual_beats": beats,
        "event_rubric": {
            "category": category,
            "scores": scores,
            "total": sum(scores.values()),
            "hard_gates": {
                "event_by_1_5_seconds": True,
                "no_idle_over_2_seconds": True,
                "visual_evidence_complete": True,
            },
            "rejection_reasons": [],
        },
    }


def _markers(tmp_path: Path) -> list[dict[str, Any]]:
    raw = [
        {
            "start": 10,
            "end": 30,
            "event_type": "intense_combat",
            "factual_summary": "Inimigo avança e a equipe vence o confronto",
            "enemy_visible": True,
            "threat": True,
            "payoff": True,
            "humor": False,
        },
        {
            "start": 40,
            "end": 80,
            "event_type": "team_humor",
            "factual_summary": "Equipe brinca depois de errar a entrada",
            "enemy_visible": False,
            "threat": False,
            "payoff": True,
            "humor": True,
        },
        {
            "start": 90,
            "end": 110,
            "event_type": "slow",
            "factual_summary": "Caminhada lenta sem confronto",
            "enemy_visible": True,
            "threat": False,
            "payoff": False,
            "humor": False,
        },
        {
            "start": 111,
            "end": 119,
            "event_type": "enemy_spotted",
            "factual_summary": "Inimigo aparece, mas o trecho termina antes da ação",
            "enemy_visible": True,
            "threat": True,
            "payoff": False,
            "humor": False,
        },
    ]
    return [
        _with_v2_evidence(
            tmp_path,
            marker,
            index,
            category=(
                "funny_failure_with_consequence"
                if marker["humor"]
                else "ambush_kill_or_near_death"
            ),
            total_score=18 if marker["event_type"] == "enemy_spotted" else 24,
        )
        for index, marker in enumerate(raw)
    ]


def _research(
    *,
    metrics: dict[str, Any] | None = None,
    captured_at: str = "2026-11-02T12:00:00-03:00",
) -> dict[str, Any]:
    source: dict[str, Any] = {
        "id": "youtube-official-search",
        "kind": "official_documentation",
        "status": "AVAILABLE",
        "url": "https://support.google.com/youtube/answer/11914225",
        "observations": [
            "YouTube Search considers metadata relevance and whether viewers watch."
        ],
    }
    if metrics is not None:
        source["metrics"] = metrics
    return {
        "captured_at": captured_at,
        "sources": [source],
        "verified_keywords": [
            {
                "term": "Arma Reforger combate",
                "evidence_ids": ["research:youtube-official-search"],
            }
        ],
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ready_inputs(
    pipeline: LiveShortsPipeline,
    source_document: dict[str, Any],
    review_template: dict[str, Any],
    *,
    approve_count: int = 1,
    music: dict[str, Any] | None = None,
    metric_claims: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    eligible = [item for item in review_template["candidates"] if item["eligible"]]
    reviews: list[dict[str, Any]] = []
    metadata: list[dict[str, Any]] = []
    render_qc: list[dict[str, Any]] = []
    for item in eligible[:approve_count]:
        candidate_id = item["candidate_id"]
        reviews.append(
            {
                "candidate_id": candidate_id,
                "visual_reviewed": True,
                "source_full_playback_completed": True,
                "storyboard_approved": True,
                "approved": True,
                "visual_notes": "Inimigo e desfecho conferidos quadro a quadro.",
            }
        )
        cta = item["cta_suggestion"]
        metadata.append(
            {
                "candidate_id": candidate_id,
                "title": f"{item['factual_summary']} | Arma Reforger"[:100],
                "description": f"{item['factual_summary']}\n\n{cta}",
                "tags": ["Arma Reforger", "combate"],
                "cta": cta,
                "related_video_id": "YyjPoVyb46E",
                "metadata_factual": True,
                "factual_evidence_ids": [item["marker_evidence_id"]],
                "packaging_promise_evidence_ids": [
                    beat["evidence_id"]
                    for beat in item["visual_beats"]
                    if beat["type"] in {"climax", "payoff"}
                ],
                "seo": {
                    "primary_keyword": "Arma Reforger combate",
                    "supporting_keywords": [],
                    "evidence_ids": ["research:youtube-official-search"],
                    "metric_claims": metric_claims or [],
                },
                "music": music or {"mode": "none", "track_id": None},
                "layout_mode": "honest_graphic",
            }
        )
        output = pipeline.workspace / "renders" / f"{candidate_id}.mp4"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(f"render:{candidate_id}".encode())
        comparisons: list[dict[str, Any]] = []
        for beat_type in ("hook", "climax", "payoff"):
            comparison: dict[str, Any] = {"type": beat_type}
            for prefix in ("source", "render", "comparison"):
                frame = output.parent / f"{candidate_id}-{beat_type}-{prefix}.jpg"
                frame.write_bytes(f"{candidate_id}:{beat_type}:{prefix}".encode())
                comparison[f"{prefix}_frame_path"] = str(frame)
                comparison[f"{prefix}_frame_sha256"] = _sha256(frame)
            comparisons.append(comparison)
        render_qc.append(
            {
                "candidate_id": candidate_id,
                "passed": True,
                "upscaled": False,
                "layout_mode": "honest_graphic",
                "no_crop": True,
                "retained_fov_percent": 100.0,
                "gameplay_rect": {"x": 0, "y": 656, "width": 1080, "height": 608},
                "source_sha256": source_document["sha256"],
                "output_path": str(output),
                "render_sha256": _sha256(output),
                "width": 1080,
                "height": 1920,
                "duration_seconds": item["duration_seconds"],
                "fps": 60.0,
                "has_audio": True,
                "first_frame_hook_verified": True,
                "critical_hud_clear": True,
                "native_audio_clear": True,
                "apparent_zoom_absent": True,
                "text_clear_of_critical_action": True,
                "sharpness_acceptable": True,
                "comparison_frames": comparisons,
                "overlay_text_applied": False,
                "sharpness_measurement": {
                    "source_variance": 120.0,
                    "render_variance": 90.0,
                    "ratio": 0.75,
                    "min_ratio": 0.55,
                    "acceptable": True,
                },
                "audio_measurement": {
                    "has_audio": True,
                    "integrated_lufs": -16.6,
                    "true_peak_dbtp": -0.5,
                    "silence_ratio": 0.0,
                    "duration_seconds": item["duration_seconds"],
                    "acceptable": True,
                    "reasons": [],
                },
            }
        )
    return reviews, metadata, render_qc


def test_capture_is_idempotent_and_persists_native_quality_evidence(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source = _source(tmp_path)

    first = pipeline.capture(source)
    second = pipeline.capture(source)

    assert first == second
    assert first["sha256"] == _sha256(source)
    assert first["quality_gate"] == {
        "passes_minimum": True,
        "short_edge_px": 1080,
        "native_1080_or_better": True,
        "native_60fps_or_better": True,
        "native_audio_present": True,
        "preferred_1080p60": True,
        "warnings": [],
        "upscale_performed": False,
    }
    assert pipeline.workspace == (
        tmp_path / "storage" / "live_capture" / "live-001" / "shorts_pipeline"
    )
    state = json.loads((pipeline.workspace / "pipeline_state.json").read_text())
    assert state["current_state"] == "CAPTURED"
    assert [item["state"] for item in state["history"]] == ["CAPTURED"]
    manifest = json.loads((pipeline.workspace / "evidence_manifest.json").read_text())
    assert manifest["remote_writes_performed"] is False
    assert manifest["publish_capability_present"] is False


def test_source_below_720p_is_recorded_but_cannot_be_analyzed(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, _probe(width=854, height=480, fps=30))
    capture = pipeline.capture(_source(tmp_path))

    assert capture["quality_gate"]["passes_minimum"] is False
    assert "SOURCE_BELOW_720P_MINIMUM" in capture["quality_gate"]["warnings"]
    with pytest.raises(PipelineGateError, match="below the 720p minimum"):
        pipeline.analyze(_markers(tmp_path))
    assert pipeline.state == PipelineState.CAPTURED


def test_replacing_source_bytes_in_same_workspace_is_rejected(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source = _source(tmp_path)
    pipeline.capture(source)
    source.write_bytes(b"different source bytes")

    with pytest.raises(PipelineGateError, match="Source bytes changed"):
        pipeline.capture(source)


def test_analyze_ranks_combat_rejects_slow_and_requires_visual_review(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))

    first = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    second = pipeline.analyze(_markers(tmp_path), research_evidence=_research())

    assert first == second
    candidates = first["candidates"]
    assert candidates[0]["event_type"] == "intense_combat"
    assert candidates[0]["score"] == 24
    assert candidates[1]["score"] == 24
    assert candidates[0]["start"] < candidates[1]["start"]
    assert candidates[0]["eligible"] is True
    assert candidates[0]["visual_review_required"] is True
    assert candidates[0]["decision"]["visual_reviewed"] is False
    humor = next(item for item in candidates if item["humor"])
    assert humor["eligible"] is True
    assert humor["duration_policy"]["hard_universal_limit_applied"] is False
    assert "OVER_35_SECONDS_REVIEW_PACING_CAREFULLY" in humor["duration_policy"][
        "warnings"
    ]
    slow = next(item for item in candidates if item["event_type"] == "slow")
    assert slow["eligible"] is False
    assert slow["score"] == 0
    assert "EXPLICITLY_WEAK_OR_SLOW" in slow["rejection_reasons"]
    incomplete = next(
        item for item in candidates if item["event_type"] == "enemy_spotted"
    )
    assert incomplete["eligible"] is False
    assert incomplete["score"] == 0
    assert "NO_CLEAR_PAYOFF" in incomplete["rejection_reasons"]
    assert "NO_COMPLETE_COMBAT_OR_HUMOR_ARC" in incomplete["rejection_reasons"]
    state = json.loads((pipeline.workspace / "pipeline_state.json").read_text())
    assert state["current_state"] == "REVIEW_REQUIRED"
    assert [entry["state"] for entry in state["history"]] == [
        "CAPTURED",
        "ANALYZED",
        "REVIEW_REQUIRED",
    ]


def test_cta_suggestions_rotate_one_primary_action_by_rank(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    markers = [
        _with_v2_evidence(tmp_path, {
            "start": index * 25,
            "end": index * 25 + 20,
            "event_type": "team_humor",
            "factual_summary": f"Equipe reage à situação inesperada número {index + 1}",
            "enemy_visible": False,
            "threat": False,
            "payoff": True,
            "humor": True,
        }, index, category="funny_failure_with_consequence")
        for index in range(5)
    ]

    template = pipeline.analyze(markers, research_evidence=_research())

    # As CTAs deixaram de ser geradas por f-string e passaram a vir do banco
    # revisado pelo dono do canal (config/knowledge/shorts_editorial.yaml),
    # com o slot {topic} preenchido pela cena. O contrato testado continua o
    # mesmo -- rotacao por rank, uma acao primaria, contextual e dentro do
    # limite -- so que sem fixar o texto, que agora e editorial.
    import yaml as _yaml

    from src.application.services.live_shorts_pipeline import _is_contextual_cta

    _bank_cfg = _yaml.safe_load(
        (
            Path(__file__).resolve().parents[2]
            / "config"
            / "knowledge"
            / "shorts_editorial.yaml"
        ).read_text(encoding="utf-8")
    )
    _rendered = {
        str(entry["text"]).format(topic=topic)
        for entry in _bank_cfg["cta"]["bank"]
        for topic in ("esse combate", "essa tensão", "esse tiro", "essa resenha", "essa ação")
    }

    suggestions = [item["cta_suggestion"] for item in template["candidates"]]
    assert len(suggestions) == 5
    for candidate, suggestion in zip(template["candidates"], suggestions, strict=True):
        assert suggestion in _rendered, f"CTA fora do banco: {suggestion}"
        assert len(suggestion) <= 48, f"CTA acima de 48 chars: {suggestion}"
        assert _is_contextual_cta(suggestion, candidate), f"CTA nao contextual: {suggestion}"
    assert len(set(suggestions)) == len(suggestions), "CTAs devem rotacionar, nao repetir"
    reviews, metadata, render_qc = _ready_inputs(
        pipeline, source_document, template, approve_count=5
    )
    report = pipeline.build_ready_for_review(
        reviews=reviews,
        metadata=metadata,
        render_qc=render_qc,
    )
    assert report["approved_count"] == 5


def test_ready_for_review_requires_visual_approval(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    reviews[0]["visual_reviewed"] = False

    with pytest.raises(PipelineGateError, match="Visual review is required"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )
    assert pipeline.state == PipelineState.REVIEW_REQUIRED


def test_ready_for_review_validates_every_gate_and_is_idempotent(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(
        pipeline, source_document, template, approve_count=2
    )

    first = pipeline.build_ready_for_review(
        reviews=reviews,
        metadata=metadata,
        render_qc=render_qc,
    )
    second = pipeline.build_ready_for_review(
        reviews=reviews,
        metadata=metadata,
        render_qc=render_qc,
    )

    assert first == second
    assert first["status"] == "READY_FOR_REVIEW"
    assert first["approved_count"] == 2
    assert all(first["gates"].values())
    assert first["gates"]["related_video_selected"] is True
    assert first["remote_writes_performed"] is False
    assert first["publication_authorized"] is False
    assert pipeline.state == PipelineState.READY_FOR_REVIEW
    state = json.loads((pipeline.workspace / "pipeline_state.json").read_text())
    assert [entry["state"] for entry in state["history"]] == [
        "CAPTURED",
        "ANALYZED",
        "REVIEW_REQUIRED",
        "READY_FOR_REVIEW",
    ]
    ctas = [item["metadata"]["cta"] for item in first["approved_candidates"]]
    assert len(ctas) == len(set(ctas))


def test_music_track_requires_matching_license_manifest(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(
        pipeline,
        source_document,
        template,
        music={"mode": "track", "track_id": "battle-bed"},
    )

    with pytest.raises(PipelineGateError, match="not in the license manifest"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )

    report = pipeline.build_ready_for_review(
        reviews=reviews,
        metadata=metadata,
        render_qc=render_qc,
        music_license_manifest={
            "tracks": [
                {
                    "track_id": "battle-bed",
                    "license": "YouTube Audio Library",
                    "attribution_required": False,
                }
            ]
        },
    )
    assert report["gates"]["music_licensed_or_none"] is True


def test_unverified_seo_metric_claim_is_rejected(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(
        pipeline,
        source_document,
        template,
        metric_claims=[
            {
                "metric": "vidiq_score",
                "value": 99,
                "evidence_ids": ["research:youtube-official-search"],
            }
        ],
    )

    with pytest.raises(PipelineGateError, match="has no value"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_primary_keyword_must_come_from_marker_or_research(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    metadata[0]["seo"]["primary_keyword"] = "Battle royale promoção garantida"

    with pytest.raises(PipelineGateError, match="not supported by facts or research"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


@pytest.mark.parametrize("related_video_id", ["", "short-id", "invalid id!"])
def test_metadata_requires_valid_related_video_id(
    tmp_path: Path, related_video_id: str
) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    metadata[0]["related_video_id"] = related_video_id

    with pytest.raises(PipelineGateError, match="valid 11-character related_video_id"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_title_leading_with_the_game_name_is_rejected(tmp_path: Path) -> None:
    """The title gate uses the candidate's configured per-media game profile."""
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    candidates_doc = pipeline._read_json(pipeline.workspace / "candidates.json", required=True)
    for candidate in candidates_doc["candidates"]:
        candidate["game"] = "Arma Reforger"
    pipeline._write_json(pipeline.workspace / "candidates.json", candidates_doc)
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    metadata[0]["title"] = "Arma Reforger: " + metadata[0]["title"]

    with pytest.raises(PipelineGateError, match="using Arma Reforger as context"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


@pytest.mark.parametrize(
    ("captured_at", "message"),
    [
        ("2026-10-25T11:59:59+00:00", "older than 7 days"),
        ("2026-11-03T12:00:01+00:00", "more than 24 hours in the future"),
        ("2026-11-02T12:00:00", "must include a timezone"),
    ],
)
def test_ready_requires_current_timezone_aware_research(
    tmp_path: Path, captured_at: str, message: str
) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(
        _markers(tmp_path), research_evidence=_research(captured_at=captured_at)
    )
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)

    with pytest.raises(PipelineGateError, match=message):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_render_qc_rejects_upscale_or_wrong_hash(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    render_qc[0]["upscaled"] = True

    with pytest.raises(PipelineGateError, match="report no upscale"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ({"width": 1000}, "9:16 aspect ratio"),
        ({"has_audio": False}, "Rendered audio is missing"),
        ({"fps": 30.0}, "does not preserve source cadence"),
        (
            {"overlay_text_applied": True, "critical_hud_clear": False},
            "critical_hud_clear=true when the render burns in text",
        ),
        (
            {"audio_measurement": {"acceptable": False, "reasons": ["true peak 0.0"]}},
            "Measured audio failed",
        ),
        (
            {
                "sharpness_measurement": {
                    "ratio": 0.2,
                    "min_ratio": 0.55,
                    "acceptable": False,
                }
            },
            "Measured sharpness is below the accepted ratio",
        ),
        ({"overlay_text_applied": None}, "requires overlay_text_applied"),
        ({"audio_measurement": None}, "requires an audio_measurement"),
        ({"sharpness_measurement": None}, "requires a sharpness_measurement"),
    ],
)
def test_render_qc_requires_vertical_audio_cadence_and_editorial_checks(
    tmp_path: Path, mutation: dict[str, Any], message: str
) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    render_qc[0].update(mutation)

    with pytest.raises(PipelineGateError, match=message):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_first_frame_hook_is_derived_from_beats_not_from_a_typed_flag() -> None:
    """A late hook must be rejected even when the QC flag claims it was verified."""
    from src.application.services.live_shorts_pipeline import _hook_is_immediate

    immediate = {"start": 10.0, "visual_beats": [{"type": "hook", "timestamp": 10.9}]}
    late = {"start": 10.0, "visual_beats": [{"type": "hook", "timestamp": 14.0}]}
    missing = {"start": 10.0, "visual_beats": [{"type": "climax", "timestamp": 11.0}]}

    assert _hook_is_immediate(immediate) is True
    assert _hook_is_immediate(late) is False
    assert _hook_is_immediate(missing) is False


def test_render_dimensions_cannot_hide_upscale_behind_false_flag(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path, _probe(width=1280, height=720, fps=60))
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    assert render_qc[0]["upscaled"] is False

    with pytest.raises(PipelineGateError, match="exceeds the native source edge"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_cta_rejects_more_than_one_primary_action(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    candidate = template["candidates"][0]
    cta = (
        f"Em 00:00:10, {candidate['factual_summary'].lower()}: "
        "Comente e inscreva-se no canal."
    )
    metadata[0]["cta"] = cta
    metadata[0]["description"] = f"{candidate['factual_summary']}\n\n{cta}"

    with pytest.raises(PipelineGateError, match="exactly one primary action"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_approved_ctas_must_be_unique_and_contextual(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(
        pipeline, source_document, template, approve_count=2
    )
    duplicate_cta = "Curtiu a equipe? Comente."
    for item in metadata:
        item["cta"] = duplicate_cta
        item["description"] = f"{item['title']}\n\n{duplicate_cta}"

    with pytest.raises(PipelineGateError, match="unique CTA"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


@pytest.mark.parametrize(
    ("field", "message"),
    [("title", "unique title"), ("description", "unique description")],
)
def test_approved_metadata_packaging_must_be_unique(
    tmp_path: Path, field: str, message: str
) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(
        pipeline, source_document, template, approve_count=2
    )
    if field == "title":
        metadata[1]["title"] = metadata[0]["title"]
    else:
        shared_description = "\n".join(
            [item["title"].split(" | ", 1)[0] for item in metadata]
            + [item["cta"] for item in metadata]
        )
        for item in metadata:
            item["description"] = shared_description

    with pytest.raises(PipelineGateError, match=message):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_cta_must_be_short_enough_for_vertical_overlay(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    source_document = pipeline.capture(_source(tmp_path))
    template = pipeline.analyze(_markers(tmp_path), research_evidence=_research())
    reviews, metadata, render_qc = _ready_inputs(pipeline, source_document, template)
    long_cta = "Nesse combate muito intenso e inesperado, comente tudo o que você faria agora."
    metadata[0]["cta"] = long_cta
    metadata[0]["description"] = f"{metadata[0]['title']}\n\n{long_cta}"

    with pytest.raises(PipelineGateError, match="at most 48 characters"):
        pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
        )


def test_boolean_only_marker_cannot_pass_without_visual_evidence(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    legacy = {
        "start": 0,
        "end": 20,
        "event_type": "intense_combat",
        "factual_summary": "Booleanos afirmam combate e payoff",
        "enemy_visible": True,
        "threat": True,
        "payoff": True,
        "humor": False,
    }

    with pytest.raises(PipelineGateError, match="event_rubric.*visual_beats|visual_beats.*event_rubric"):
        pipeline.analyze([legacy], research_evidence=_research())


def test_candidate_with_missing_climax_frame_is_ineligible(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    marker = _markers(tmp_path)[0]
    climax = next(beat for beat in marker["visual_beats"] if beat["type"] == "climax")
    Path(climax["frame_path"]).unlink()

    template = pipeline.analyze([marker], research_evidence=_research())

    assert template["candidates"][0]["eligible"] is False
    assert "VISUAL_BEAT_FRAME_MISSING_CLIMAX" in template["candidates"][0]["rejection_reasons"]


@pytest.mark.parametrize(
    "category",
    [
        "explosion_or_destruction",
        "ambush_kill_or_near_death",
        "funny_failure_with_consequence",
        "difficult_skill_with_risk_and_resolution",
        "demonstrated_micro_tip",
    ],
)
def test_complete_visual_arcs_pass_all_accepted_examples(tmp_path: Path, category: str) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    base = _markers(tmp_path)[0]
    base["event_rubric"]["category"] = category

    candidate = pipeline.analyze([base], research_evidence=_research())["candidates"][0]

    assert candidate["eligible"] is True
    assert candidate["score"] == 24


def test_rubric_rejects_static_shots_without_legible_result(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    marker = _markers(tmp_path)[0]
    marker["event_type"] = "static_aiming"
    marker["factual_summary"] = "Mira parada e disparos sem resultado compreensível"
    marker["event_rubric"]["scores"].update(
        {"clarity": 2, "progression": 1, "payoff": 1, "final_legibility": 1}
    )
    marker["event_rubric"]["total"] = sum(marker["event_rubric"]["scores"].values())

    candidate = pipeline.analyze([marker], research_evidence=_research())["candidates"][0]

    assert candidate["eligible"] is False
    assert "RUBRIC_BELOW_24" in candidate["rejection_reasons"]
    assert "RUBRIC_PAYOFF_BELOW_4" in candidate["rejection_reasons"]


def test_recording_brief_is_generated_only_when_nothing_passes(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    weak = _markers(tmp_path)[2]
    pipeline.analyze([weak], research_evidence=_research())

    brief = pipeline.build_recording_brief()

    assert brief["schema_version"] == 2
    assert brief["shots"][0]["beat"] == "hook"
    assert brief["shots"][-1]["beat"] == "payoff"
    assert brief["remote_writes_performed"] is False


def test_recurring_pattern_requires_three_independent_channels(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    research = _research()
    research["sources"][0]["channel_id"] = "only-one"
    research["pattern_claims"] = [
        {
            "statement": "O mecanismo é recorrente",
            "evidence_ids": ["research:youtube-official-search"],
        }
    ]

    with pytest.raises(PipelineGateError, match="three independent channels"):
        pipeline.register_research_evidence(research)


def test_vidiq_unavailable_requires_explicit_credit_reason(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    pipeline.capture(_source(tmp_path))
    research = _research()
    research["sources"].append(
        {
            "id": "vidiq",
            "provider": "vidiq",
            "status": "UNAVAILABLE",
            "reason": "guess",
            "observations": [],
        }
    )

    with pytest.raises(PipelineGateError, match="VIDIQ_UNAVAILABLE_CREDITS"):
        pipeline.register_research_evidence(research)


@pytest.mark.parametrize("live_id", ["Ag250vhucYQ", "KP8Lk2P90Uc-replay-final"])
def test_legacy_real_workspaces_cannot_satisfy_v2_on_manual_flags_alone(live_id: str) -> None:
    root = Path("storage/live_capture") / live_id / "shorts_pipeline"
    if not (root / "markers.json").exists():
        pytest.skip(
            f"local production workspace storage/live_capture/{live_id} not present "
            "(gitignored real data, not a committed fixture; T01 hermeticity)"
        )
    markers = json.loads((root / "markers.json").read_text(encoding="utf-8"))["markers"]
    ready = json.loads((root / "ready_for_review.json").read_text(encoding="utf-8"))

    assert markers
    assert all("visual_beats" not in marker for marker in markers)
    assert all(
        item["metadata"].get("layout_mode") == "center_crop"
        for item in ready["approved_candidates"]
    )
