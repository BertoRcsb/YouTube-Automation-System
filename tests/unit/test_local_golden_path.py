from __future__ import annotations

import pytest
from PIL import Image

from src.infrastructure.ai.local_visual_provider import LocalVisualAiProvider
from src.interfaces.cli.pipeline_commands import (
    PipelineRunStore,
    _quality_gate,
    build_highlight_keep_segments,
    build_keep_segments,
)


def test_build_keep_segments_cuts_high_severity_ranges():
    keeps = build_keep_segments(
        [
            {"start": 10, "end": 20, "severity": 0.7},
            {"start": 22, "end": 30, "severity": 0.8},
            {"start": 40, "end": 44, "severity": 0.2},
        ],
        duration=60,
    )

    assert keeps == [(0.0, 10.0), (30.0, 60.0)]


def test_build_highlight_keep_segments_edits_long_video():
    keeps = build_highlight_keep_segments(
        [
            {"seconds": 100, "confidence": 0.9},
            {"seconds": 900, "confidence": 0.8},
            {"seconds": 1800, "confidence": 0.7},
        ],
        duration=2184,
    )

    assert keeps
    assert sum(end - start for start, end in keeps) < 2184
    assert any(82 <= start <= 100 for start, _end in keeps)


@pytest.mark.asyncio
async def test_local_visual_provider_uses_real_frame_metrics(tmp_path):
    dark = tmp_path / "dark.jpg"
    bright = tmp_path / "bright.jpg"
    Image.new("RGB", (320, 180), "black").save(dark)
    img = Image.new("RGB", (320, 180), "white")
    for x in range(0, 320, 8):
        for y in range(0, 180, 8):
            if (x + y) % 16 == 0:
                img.putpixel((x, y), (0, 0, 0))
    img.save(bright)

    result = await LocalVisualAiProvider().analyze_video(
        transcript="",
        metadata={"duration_seconds": 20},
        frames_analysis={"frame_paths": [str(dark), str(bright)]},
    )

    assert result.capability == "LOCAL_VISUAL_ANALYSIS"
    assert result.scenes
    assert result.engagement_score > 0


def test_quality_gate_requires_review_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    store = PipelineRunStore("quality")
    final = tmp_path / "final.mp4"
    thumb = tmp_path / "thumb.jpg"
    final.write_bytes(b"video")
    thumb.write_bytes(b"thumb")
    store.put("rendered_file", str(final))
    store.put("render_probe", {"has_audio": True, "height": 1080})
    store.put("source_probe", {"height": 1080, "duration_seconds": 60})
    store.put("final_title", "Arma Reforger: combate intenso")
    store.put("final_description", "Descricao baseada em evidencias reais")
    store.put("final_tags", ["arma reforger"])
    store.put("thumbnail_winner", str(thumb))
    store.put("edit_decisions", [{"decision": "KEEP"}])
    store.put("publication_score_breakdown", {"passes": True})
    store.put("package_pair_audit", {"pass": True, "score": 95})
    store.put("timeline_map", {"mappings": [{"start_ms": 0, "end_ms": 60000}]})

    hard_problems, soft_warnings = _quality_gate(store)
    assert hard_problems == []
    assert soft_warnings == []


def test_quality_gate_blocks_missing_thumbnail(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    store = PipelineRunStore("quality-missing")
    final = tmp_path / "final.mp4"
    final.write_bytes(b"video")
    store.put("rendered_file", str(final))
    store.put("render_probe", {"has_audio": True, "height": 1080})
    store.put("source_probe", {"height": 1080})
    store.put("final_title", "Arma Reforger")
    store.put("final_description", "Descricao")
    store.put("final_tags", ["arma reforger"])
    store.put("edit_decisions", [{"decision": "KEEP"}])

    hard_problems, soft_warnings = _quality_gate(store)
    assert "THUMBNAIL_MISSING" in hard_problems


def test_quality_gate_demotes_score_gates_to_warnings(tmp_path, monkeypatch):
    """Score gates below 90 are recorded as warnings, not hard blockers."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    store = PipelineRunStore("quality-score-warning")
    final = tmp_path / "final.mp4"
    thumb = tmp_path / "thumb.jpg"
    final.write_bytes(b"video")
    thumb.write_bytes(b"thumb")
    store.put("rendered_file", str(final))
    store.put("render_probe", {"has_audio": True, "height": 1080})
    store.put("source_probe", {"height": 1080, "duration_seconds": 60})
    store.put("final_title", "Arma Reforger: combate")
    store.put("final_description", "Descricao baseada em evidencias")
    store.put("final_tags", ["arma reforger"])
    store.put("thumbnail_winner", str(thumb))
    store.put("edit_decisions", [{"decision": "KEEP"}])
    # Score below 90: should become a warning, not a blocker
    store.put("publication_score_breakdown", {"passes": False, "score": 85})
    store.put("package_pair_audit", {"pass": False, "score": 85})
    store.put("timeline_map", {"mappings": [{"start_ms": 0, "end_ms": 60000}]})
    store.state["optimization_level"] = "MAX"

    hard_problems, soft_warnings = _quality_gate(store)
    assert hard_problems == []
    assert "PUBLICATION_SCORE_BELOW_90_OR_COMPONENT_MISSING" in soft_warnings
    assert "TITLE_THUMBNAIL_PAIR_BELOW_90" in soft_warnings
