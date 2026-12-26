from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from src.application.services.short_composition import (
    CompositionGateError,
    ShortCompositionPlanner,
    ShortCopyPlanner,
    validate_cta_bank,
)
from src.application.services.shorts_renderer import ShortsRenderer, ShortsRenderError
from src.infrastructure.video.ffprobe import VideoProbeResult

pytestmark = pytest.mark.unit


def _source(tmp_path: Path, live_id: str, *, height: int = 1080) -> dict:
    path = tmp_path / f"{live_id}.mp4"
    path.write_bytes(live_id.encode())
    return {
        "live_id": live_id,
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "probe": {
            "width": 1920 if height == 1080 else 1280,
            "height": height,
            "fps": 60.0,
            "duration_seconds": 400.0,
        },
    }


def _candidate(
    live_id: str, candidate_id: str, start: float, *, theme: str = "fortaleza", score: int = 28
) -> dict:
    return {
        "live_id": live_id,
        "candidate_id": candidate_id,
        "start": start,
        "end": start + 20,
        "eligible": True,
        "score": score,
        "operation_id": theme,
        "factual_summary": "Um inimigo apareceu na entrada da fortaleza",
        "visual_evidence_ids": [f"frame:{candidate_id}:hook", f"frame:{candidate_id}:payoff"],
    }


def _bank() -> list[dict]:
    config = yaml.safe_load(
        Path("config/knowledge/shorts_editorial.yaml").read_text(encoding="utf-8")
    )
    return config["cta"]["bank"]


def test_cta_bank_has_30_unique_valid_single_action_entries() -> None:
    bank = _bank()
    validate_cta_bank(bank)
    assert len(bank) >= 30
    assert len({item["text"].casefold() for item in bank}) == len(bank)
    assert all(len(item["text"]) <= 64 and item["text"].count("\n") <= 1 for item in bank)


def test_auto_prefers_coherent_same_live_montage_and_uses_weakest_native_resolution(
    tmp_path: Path,
) -> None:
    sources = [_source(tmp_path, "live-a", height=1080), _source(tmp_path, "live-b", height=720)]
    candidates = [
        _candidate("live-a", "one", 10),
        _candidate("live-a", "two", 40),
        _candidate("live-b", "three", 10),
    ]
    result = ShortCompositionPlanner().compose(
        live_id="live-a", sources=sources, candidates=candidates
    )
    montage = result["compositions"][0]
    assert montage["composition_type"] == "montage"
    assert [item["narrative_role"] for item in montage["segments"]] == ["hook", "payoff"]
    assert montage["output"]["width"] == 1080
    assert montage["duration_seconds"] == 40
    assert result["remote_writes"] == 0


def test_cross_source_montage_downgrades_to_720_without_upscale(tmp_path: Path) -> None:
    sources = [_source(tmp_path, "live-a", height=1080), _source(tmp_path, "live-b", height=720)]
    candidates = [_candidate("live-a", "one", 10), _candidate("live-b", "two", 20)]
    result = ShortCompositionPlanner().compose(
        live_id="live-a", sources=sources, candidates=candidates, scope="catalog"
    )
    montage = result["compositions"][0]
    assert montage["composition_type"] == "montage"
    assert montage["output"] == {
        "width": 720,
        "height": 1280,
        "fps": 60.0,
        "layout_mode": "honest_graphic",
        "upscaled": False,
    }


def test_rejects_source_below_720_and_composition_over_180(tmp_path: Path) -> None:
    with pytest.raises(CompositionGateError, match="below 720p"):
        ShortCompositionPlanner().compose(
            live_id="bad", sources=[_source(tmp_path, "bad", height=480)], candidates=[]
        )
    source = _source(tmp_path, "live-a")
    candidates = [
        _candidate("live-a", str(index), index * 31) | {"end": index * 31 + 31}
        for index in range(6)
    ]
    result = ShortCompositionPlanner().compose(
        live_id="live-a", sources=[source], candidates=candidates, max_outputs=1
    )
    assert result["alternatives_evaluated"][0]["eligible"] is False
    assert "DURATION_OVER_180_SECONDS" in result["alternatives_evaluated"][0]["rejection_reasons"]


def test_copy_is_contextual_selects_tone_and_censors_only_confident_words(tmp_path: Path) -> None:
    source = _source(tmp_path, "live-a")
    composition = ShortCompositionPlanner().compose(
        live_id="live-a",
        sources=[source],
        candidates=[_candidate("live-a", "one", 10)],
        scope="single-event",
        max_outputs=1,
    )["compositions"][0]
    plan = ShortCopyPlanner(_bank()).plan(
        composition,
        transcript=[
            {"word": "caralho", "start": 1.0, "end": 1.4, "confidence": 0.98},
            {"word": "talvez", "start": 2.0, "end": 2.4, "confidence": 0.4},
        ],
    )
    hook = plan["overlays"][0]["text"]
    assert "fortaleza" in hook.casefold()
    assert "Esse inimigo: deixe seu like" not in hook
    assert plan["tone"] == "cinematic"
    assert plan["audio_censorship"] == [
        {"start": 1.0, "end": 1.35, "mode": "bleep", "confirmed": True}
    ]
    assert any("*" in item["text"] for item in plan["overlays"] if item["kind"] == "caption")
    assert all(item.get("text") != "talvez" for item in plan["overlays"])


def test_renderer_dry_run_has_multiple_inputs_hard_cuts_and_180_second_gate(tmp_path: Path) -> None:
    sources = [_source(tmp_path, "live-a"), _source(tmp_path, "live-b", height=720)]
    composition = ShortCompositionPlanner().compose(
        live_id="live-a",
        sources=sources,
        candidates=[_candidate("live-a", "one", 10), _candidate("live-b", "two", 20)],
        scope="catalog",
        max_outputs=1,
    )["compositions"][0]
    probes = {
        str(Path(item["path"]).resolve()): VideoProbeResult(
            400, item["probe"]["width"], item["probe"]["height"], 60, "h264", "aac", 8000, True
        )
        for item in sources
    }
    renderer = ShortsRenderer(probe=lambda path: probes[str(Path(path).resolve())])
    result = renderer.render_composition(composition, tmp_path / "out.mp4")
    assert result.dry_run is True
    assert result.command.count("-i") == 2
    assert "concat=n=2:v=1:a=1" in result.command[result.command.index("-filter_complex") + 1]
    bad = dict(composition, segments=[dict(composition["segments"][0], source_end=211.0)])
    with pytest.raises(ShortsRenderError, match="180"):
        renderer.render_composition(bad, tmp_path / "bad.mp4")
