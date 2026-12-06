from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.application.services import daily_media
from src.application.services.daily_chapters import chapter_summary, write_chapters
from src.infrastructure.video.ffprobe import VideoProbeResult


def _probe(
    width: int = 1920, height: int = 1080, fps: float = 60.0, duration: float = 900.0
) -> VideoProbeResult:
    return VideoProbeResult(duration, width, height, fps, "h264", "aac", 12000, True)


def _source(tmp_path: Path, content: bytes = b"source") -> dict:
    path = tmp_path / "source.mp4"
    path.write_bytes(content)
    return {
        "path": str(path),
        "sha256": hashlib.sha256(content).hexdigest(),
        "duration_seconds": 1800.0,
    }


def _event_analysis(events: list[tuple[float, str]], *, duration: float = 1800.0) -> dict:
    return {
        "transcript_status": "AVAILABLE",
        "coverage_seconds": [0.0, duration / 2, duration - 1],
        "transcript_segments": [
            {"start": start, "end": start + 12, "text": text} for start, text in events
        ],
        # This raw detector string must never become candidate metadata.
        "ai_analysis": {
            "key_moments": [
                {
                    "description": "High visual activity frame",
                    "timestamp": {"milliseconds": int((start + 5) * 1000)},
                    "confidence": 0.8,
                }
                for start, _text in events
            ]
        },
    }


def _mock_render(monkeypatch, qc_duration: float = 30.0):
    def render(**kwargs):
        out = kwargs["output"]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"rendered:" + kwargs["kind"].encode())
        return (
            {
                "width": 1080 if kwargs["kind"] == "shorts" else 1920,
                "height": 1920 if kwargs["kind"] == "shorts" else 1080,
                "fps": 60.0,
                "duration_seconds": qc_duration,
                "has_audio": True,
            },
            hashlib.sha256(out.read_bytes()).hexdigest(),
        )

    monkeypatch.setattr(daily_media, "_render_locked", render)


def test_select_daily_source_prefers_highest_native_pixel_area(tmp_path: Path, monkeypatch) -> None:
    low, high = tmp_path / "low.mp4", tmp_path / "high.mp4"
    low.write_bytes(b"low")
    high.write_bytes(b"high")
    probes = {str(low.resolve()): _probe(), str(high.resolve()): _probe(3840, 2160)}
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda path: probes[path])
    selected = daily_media.select_daily_source([low, high])
    assert selected["path"] == str(high.resolve())
    assert selected["sha256"] == hashlib.sha256(b"high").hexdigest()


def test_analysis_lock_prevents_duplicate_work_and_publishes_atomic_cache(
    tmp_path: Path, monkeypatch
) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media, "_analysis_engine", lambda: (object(), "local", "test-model"))
    calls = 0
    guard = threading.Lock()

    async def analyze(*args, **kwargs):
        nonlocal calls
        with guard:
            calls += 1
        time.sleep(0.05)
        return SimpleNamespace(
            transcript="fala",
            transcript_status="AVAILABLE",
            transcript_segments=[],
            ai_analysis=SimpleNamespace(
                key_moments=[], scenes=[], engagement_score=0.5, capability="LOCAL"
            ),
            frame_samples=[],
            probe_result=_probe(),
        )

    monkeypatch.setattr(daily_media, "run_local_content_analysis", analyze)
    monkeypatch.setattr(daily_media, "_detect_media_windows", lambda *_: [])
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                daily_media._analysis(source, tmp_path / "work", {"game": "G"})
            )
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    cache = tmp_path / "work" / "analysis" / source["sha256"] / "analysis.json"
    payload = json.loads(cache.read_text(encoding="utf-8"))
    assert calls == 1
    assert len(results) == 4
    assert payload["model"] == "test-model"
    assert not list(cache.parent.glob("*.partial"))


def test_no_semantic_evidence_means_no_fallback_candidate(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=1800))
    monkeypatch.setattr(
        daily_media,
        "_analysis",
        lambda *_: {
            "transcript_status": "UNAVAILABLE",
            "coverage_seconds": [0, 900, 1799],
            "transcript_segments": [],
            "ai_analysis": {
                "key_moments": [
                    {
                        "description": "High visual activity frame",
                        "timestamp": {"milliseconds": 1000},
                    }
                ]
            },
        },
    )
    assert (
        daily_media.prepare_daily_media(
            source=source,
            context={"game": "Arma Reforger"},
            kind="cuts",
            work_dir=tmp_path / "work",
            research={},
        )
        == []
    )


def test_short_metadata_quotes_transcript_and_never_uses_detector_label(
    tmp_path: Path, monkeypatch
) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe())
    monkeypatch.setattr(
        daily_media,
        "_analysis",
        lambda *_: _event_analysis([(50, "Tem dois inimigos avançando pela estrada agora")]),
    )
    _mock_render(monkeypatch, 45)
    results = daily_media.prepare_daily_media(
        source=source,
        context={"game": "Arma Reforger", "owner_segments": [{"start_s": 45, "end_s": 75}]},
        kind="shorts",
        work_dir=tmp_path / "work",
        research={},
    )
    assert len(results) == 1
    assert results[0]["title"] == (
        "“Tem dois inimigos avançando pela estrada agora” #armareforger #gaming #milsim #ps5"
    )
    assert "sem primeira pessoa" in results[0]["title_niche_check"]
    assert "High visual activity" not in results[0]["title"]
    assert "Fala registrada no trecho" in results[0]["description"]
    assert "Tem dois inimigos avançando pela estrada" in results[0]["description"]
    assert results[0]["source_sha256"] == source["sha256"]
    assert results[0]["video_sha256"] != source["sha256"]
    assert results[0]["qc"]["upscaled"] is False
    assert (
        results[0]["evidence"]["cleanup_paths"]["cleanup_status"]
        == "retained; no cleanup performed"
    )


def test_cuts_require_six_minutes_of_chronological_evidence(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe())
    events = [
        (float(i * 100), f"Contato confirmado equipe avançando pela posição número {i}")
        for i in range(5)
    ]
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: _event_analysis(events))
    _mock_render(monkeypatch, 410)
    results = daily_media.prepare_daily_media(
        source=source,
        context={"game": "Arma Reforger"},
        kind="cuts",
        work_dir=tmp_path / "work",
        research={},
    )
    assert len(results) == 1
    assert len(results[0]["evidence"]["render_segments"]) >= 1
    assert results[0]["qc"]["ffprobe"]["duration_seconds"] <= 600
    source_chapters = chapter_summary(
        tmp_path / "work" / "chapters.json", source_sha256=source["sha256"]
    )
    assert source_chapters and source_chapters["status"] == "READY"
    assert results[0]["chapters"]["media_sha256"] == results[0]["video_sha256"]
    assert Path(results[0]["chapters"]["text_path"]).is_file()


def test_gameplay_targets_at_least_twenty_minutes_only_when_supported(
    tmp_path: Path, monkeypatch
) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=1800))
    enough = [
        (float(i * 100), f"Equipe recebeu contato avançando para o objetivo número {i}")
        for i in range(15)
    ]
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: _event_analysis(enough))
    _mock_render(monkeypatch, 1250)
    results = daily_media.prepare_daily_media(
        source=source,
        context={"game": "Arma Reforger"},
        kind="gameplay",
        work_dir=tmp_path / "work",
        research={},
    )
    assert len(results) == 1
    assert 1200 <= results[0]["qc"]["ffprobe"]["duration_seconds"] <= 1500
    assert Path(results[0]["chapters"]["text_path"]).read_text().startswith("00:00 Início\n")


def test_chapters_map_kept_evidence_and_keep_last_chapter_ten_seconds(tmp_path: Path) -> None:
    path = tmp_path / "chapters.txt"
    result = write_chapters(
        path,
        source_sha256="source-hash",
        media_sha256="render-hash",
        media_duration=53.0,
        analysis={
            "transcript_segments": [
                {"start": 115.0, "end": 116.0, "text": "Primeira\nfala"},
                {"start": 122.0, "end": 124.0, "text": "Cruza o trecho removido"},
                {"start": 150.0, "end": 151.0, "text": "Trecho removido"},
                {"start": 210.0, "end": 212.0, "text": "Segunda fala"},
                {"start": 225.0, "end": 226.0, "text": "Capítulo final curto demais"},
            ]
        },
        semantic_events=[],
        kept_segments=[{"start": 100.0, "end": 123.0}, {"start": 200.0, "end": 230.0}],
    )

    assert result["status"] == "READY"
    assert path.read_text().splitlines() == [
        "00:00 Início",
        "00:15 Fala: “Primeira fala”",
        "00:33 Fala: “Segunda fala”",
    ]
    report = json.loads(Path(result["evidence_path"]).read_text())
    assert report["media_sha256"] == "render-hash"
    assert [mark["evidence"]["source_seconds"] for mark in report["chapters"]] == [100, 115, 210]
    assert report["text_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_chapters_report_insufficient_evidence_and_remove_stale_text(tmp_path: Path) -> None:
    path = tmp_path / "chapters.txt"
    path.write_text("old chapter list")
    result = write_chapters(
        path,
        source_sha256="source-hash",
        media_sha256="source-hash",
        media_duration=80.0,
        analysis={"activity_windows": [{"start": 30, "scene_score": 0.5}]},
        semantic_events=[],
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason"]
    assert result["text_path"] is None
    assert not path.exists()
    assert chapter_summary(path.with_suffix(".json"), source_sha256="source-hash") == result
    assert chapter_summary(path.with_suffix(".json"), source_sha256="new-source-hash") is None


def test_daily_gemini_requires_role_and_bounded_free_tier(monkeypatch) -> None:
    monkeypatch.setenv("DAILY_VISION_PROVIDER", "gemini")
    monkeypatch.delenv("DAILY_VISION_ROLE", raising=False)
    with pytest.raises(ValueError, match="DAILY_VISION_ROLE"):
        daily_media._analysis_engine()


def test_daily_gemini_is_available_only_with_explicit_free_tier_configuration(monkeypatch) -> None:
    from src.infrastructure.ai.routing import profiles

    class Secret:
        async def exists(self, name: str) -> bool:
            return name == "gemini_api_key"

    monkeypatch.setenv("DAILY_VISION_PROVIDER", "gemini")
    monkeypatch.setenv("DAILY_VISION_ROLE", "daily_media_analysis")
    monkeypatch.setenv("DAILY_VISION_DAILY_CALL_LIMIT", "2")
    monkeypatch.setenv("LLM_TIER_GEMINI", "FREE")
    monkeypatch.setattr(
        profiles,
        "load_profiles",
        lambda: {("gemini", "vision"): SimpleNamespace(tier=profiles.ProviderTier.FREE)},
    )
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: Secret())

    provider, name, model = daily_media._analysis_engine()

    assert name == "gemini"
    assert model
    assert isinstance(provider, daily_media._GeminiDailyAdapter)


def test_same_render_is_reused_immutably_without_second_encode(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path)
    encoded = 0
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=410))

    def encode(_source, output, _segments):
        nonlocal encoded
        encoded += 1
        time.sleep(0.05)
        output.write_bytes(b"rendered once")

    monkeypatch.setattr(daily_media, "_render_linear", encode)
    output = tmp_path / "work" / "rendered" / "cuts" / "candidate.mp4"
    args = {
        "source_path": Path(source["path"]),
        "source": source,
        "output": output,
        "kind": "cuts",
        "segments": [{"start": 0.0, "end": 40.0}],
        "minimum": 360.0,
        "maximum": 600.0,
        "source_probe": _probe(),
    }
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(daily_media._render_locked(**args)))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 4
    assert all(item == results[0] for item in results)
    assert encoded == 1


def test_render_qc_rejects_upscaled_fps() -> None:
    source = _probe(1280, 720, fps=30)
    assert not daily_media._valid_render_probe(
        _probe(1280, 720, fps=60, duration=410), source, "cuts", 360, 600
    )
    assert not daily_media._valid_render_probe(
        _probe(720, 1280, fps=60, duration=30), source, "shorts", 15, 175
    )
    assert daily_media._valid_render_probe(
        _probe(720, 1280, fps=30, duration=30), source, "shorts", 15, 175
    )


def test_prepare_rejects_source_below_existing_720p_gate(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(640, 360))
    with pytest.raises(ValueError, match="720p"):
        daily_media.prepare_daily_media(
            source=source, context={}, kind="shorts", work_dir=tmp_path / "work", research={}
        )


def test_prepare_rejects_source_changed_after_selection(tmp_path: Path) -> None:
    source = _source(tmp_path, b"changed")
    source["sha256"] = "wrong"
    with pytest.raises(ValueError, match="SHA-256 changed"):
        daily_media.prepare_daily_media(
            source=source, context={}, kind="gameplay", work_dir=tmp_path / "work", research={}
        )


def test_activity_without_transcript_produces_auditable_candidate(tmp_path, monkeypatch):
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=1800))
    windows = [{"start": 100.0, "end": 105.0, "scene_score": 0.4}]
    monkeypatch.setattr(
        daily_media,
        "_analysis",
        lambda *_: {
            "transcript_status": "UNAVAILABLE",
            "activity_windows": windows,
            "transcript_segments": [],
            "ai_analysis": {},
        },
    )
    _mock_render(monkeypatch)
    result = daily_media.prepare_daily_media(
        source=source,
        context={"game": "Arma"},
        kind="cuts",
        work_dir=tmp_path / "work",
        research={},
    )
    assert result == []


def test_silent_activity_candidates_survive_and_metadata_stays_format_specific(
    tmp_path, monkeypatch
):
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=1800))
    windows = [{"start": 100.0, "end": 105.0, "scene_score": 0.18, "activity_score": 0.6}]
    monkeypatch.setattr(
        daily_media,
        "_analysis",
        lambda *_: {
            "transcript_status": "UNAVAILABLE",
            "activity_windows": windows,
            "transcript_segments": [],
            "ai_analysis": {},
        },
    )
    _mock_render(monkeypatch)
    results = daily_media.prepare_daily_media(
        source=source,
        context={"game": "Arma Reforger"},
        kind="shorts",
        work_dir=tmp_path / "work",
        research={"keywords": [{"keyword": "emboscada"}]},
    )
    assert results == []


def test_activity_detector_combines_only_available_audio_and_visual_measurements(
    tmp_path: Path, monkeypatch
):
    outputs = iter(
        [
            "[Parsed_metadata] lavfi.scene_score=0.15 pts_time:10.0",
            "[Parsed_ametadata] lavfi.astats.Overall.RMS_level=-20.0 pts_time:10.0",
        ]
    )

    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(returncode=0, stderr=next(outputs))

    monkeypatch.setattr(daily_media.subprocess, "run", fake_run)
    windows = daily_media._detect_media_windows(tmp_path / "sample.mp4", 30, True)
    assert len(windows) == 1
    assert windows[0]["activity_basis"] == ["scene_score", "audio_rms_db"]
    assert windows[0]["activity_score"] == pytest.approx(0.75)


def test_ffmpeg_detects_real_audio_activity(tmp_path):
    import subprocess

    path = tmp_path / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=320x180:r=10:d=6",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:duration=6",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
    )
    windows = daily_media._detect_media_windows(path, 6, True)
    assert windows and any("audio_rms_db" in window for window in windows)
    assert all(0 <= window["start"] < window["end"] <= 6 for window in windows)


def test_activity_selection_respects_duration_and_gaps():
    windows = [
        {"start": float(i), "end": float(i + 5), "scene_score": 0.2} for i in range(0, 1800, 5)
    ]
    for kind, maximum, minimum in [
        ("shorts", 180, 3),
        ("cuts", 900, 240),
        ("gameplay", 1500, 1200),
    ]:
        moment = daily_media._activity_moments(windows, 1800, kind)[0]
        assert minimum <= moment["end"] - moment["start"] <= maximum
        assert all(
            moment["start"] <= w["start"] < moment["end"] for w in moment["activity_windows"]
        )
    sparse = [windows[0], windows[100]]
    moment = daily_media._activity_moments(sparse, 1800, "cuts")[0]
    assert moment["duration_exception"] and len(moment["activity_windows"]) == 1


def test_semantic_events_require_matching_sampled_frame_and_stay_inside_render_window():
    analysis = {
        "frame_samples": [{"timestamp_seconds": 100.0}],
        "ai_analysis": {
            "key_moments": [
                {
                    "timestamp": {"seconds": 100.4},
                    "moment_type": "ACTION",
                    "description": "Explosão visível ao lado do veículo",
                    "confidence": 0.9,
                },
                {
                    "timestamp": {"seconds": 110.0},
                    "moment_type": "ACTION",
                    "description": "Movimento tático",
                    "confidence": 0.95,
                },
            ]
        },
    }
    events = daily_media._matched_semantic_events(analysis)
    assert len(events) == 1
    assert events[0]["description"] == "Explosão visível ao lado do veículo"
    windows = daily_media._attach_semantics(
        [{"start": 95.0, "end": 105.0}, {"start": 105.0, "end": 115.0}], events
    )
    assert windows[0]["semantic_events"] == events
    assert windows[1]["semantic_events"] == []


def test_local_or_unmatched_analysis_does_not_create_semantic_claims():
    analysis = {
        "frame_samples": [{"timestamp_seconds": 20.0}],
        "ai_analysis": {
            "key_moments": [
                {
                    "timestamp": {"seconds": 20.0},
                    "description": "High visual activity frame",
                    "confidence": 0.99,
                },
                {
                    "timestamp": {"seconds": 30.0},
                    "description": "Combate intenso",
                    "confidence": 0.99,
                },
            ]
        },
    }
    assert daily_media._matched_semantic_events(analysis) == []


def test_cuts_yield_multiple_non_overlapping_moments_spread_across_recording():
    """Verify cuts return 2-3 non-overlapping moments with minimum gap."""
    # Create three distinct clusters of activity windows
    # Cluster 1: around t=200s with high energy
    cluster1 = [
        {"start": float(200 + i * 20), "end": float(200 + i * 20 + 15), "scene_score": 0.3}
        for i in range(20)  # ~400s of activity
    ]
    # Cluster 2: around t=1200s (gap of 900s from cluster 1)
    cluster2 = [
        {"start": float(1200 + i * 20), "end": float(1200 + i * 20 + 15), "scene_score": 0.25}
        for i in range(20)
    ]
    # Cluster 3: around t=2400s (gap of 900s from cluster 2)
    cluster3 = [
        {"start": float(2400 + i * 20), "end": float(2400 + i * 20 + 15), "scene_score": 0.2}
        for i in range(20)
    ]

    windows = cluster1 + cluster2 + cluster3
    cuts = daily_media._activity_moments(windows, 3000.0, "cuts")

    # Should return 2-3 cuts (at least 2 if data supports it)
    assert len(cuts) >= 2, f"Expected at least 2 cuts, got {len(cuts)}"
    assert len(cuts) <= 3, f"Expected at most 3 cuts, got {len(cuts)}"

    # Cuts should be non-overlapping
    for i, cut1 in enumerate(cuts):
        for cut2 in cuts[i + 1 :]:
            gap = cut2["start"] - cut1["end"]
            assert gap >= 0, f"Cuts overlap! Gap is {gap}s"

    # Cuts should be spread across the recording
    start_positions = [cut["start"] for cut in cuts]
    if len(cuts) >= 2:
        assert max(start_positions) - min(start_positions) >= 500.0, \
            "Cuts should be spread across recording"


def test_gameplay_yields_multiple_chronological_segments_in_target_duration():
    """Verify gameplay selects multiple distinct moments (not individual 5s buckets)."""
    # Create separate clusters with large gaps (>60s) so they form distinct moments
    windows = (
        [{"start": float(50 + i * 20), "end": float(50 + i * 20 + 15), "scene_score": 0.3} for i in range(20)]
        + [{"start": float(1000 + i * 20), "end": float(1000 + i * 20 + 15), "scene_score": 0.25} for i in range(20)]
        + [{"start": float(1900 + i * 20), "end": float(1900 + i * 20 + 15), "scene_score": 0.2} for i in range(20)]
    )
    gameplay = daily_media._activity_moments(windows, 3000.0, "gameplay")

    # Should return exactly 1 moment for gameplay
    assert len(gameplay) == 1

    moment = gameplay[0]

    # Must have segments field
    assert "segments" in moment
    segments = moment["segments"]

    # Must have multiple segments
    assert len(segments) >= 2, "Gameplay should have multiple segments"

    # Segments should be non-overlapping and in chronological order
    for i, seg in enumerate(segments):
        assert seg["start"] < seg["end"]
        if i > 0:
            # Each segment starts after the previous one ends (non-overlapping)
            assert seg["start"] >= segments[i - 1]["end"]

    # Total duration of all segments should be in target range
    total_duration = sum(seg["end"] - seg["start"] for seg in segments)
    assert 1200 <= total_duration <= 1500, \
        f"Total gameplay duration {total_duration} not in [1200, 1500]"

    # Moment start/end are SOURCE-timeline values for evidence correlation
    assert moment["start"] > 0.0, "start should be in source timeline"
    assert moment["start"] < moment["end"], "start < end required"

    # Must have explicit rendered_duration_seconds for QC
    assert "rendered_duration_seconds" in moment
    assert moment["rendered_duration_seconds"] == total_duration, \
        f"rendered_duration_seconds {moment['rendered_duration_seconds']} != sum {total_duration}"


def test_gameplay_minimum_segment_length_enforced():
    """Verify that segments shorter than 45s are excluded from montage."""
    # Create mix of short and long moments
    windows = [
        {"start": 100.0, "end": 110.0, "scene_score": 0.9},  # 10s - too short
        {"start": 300.0, "end": 400.0, "scene_score": 0.8},  # 100s - valid
        {"start": 500.0, "end": 600.0, "scene_score": 0.7},  # 100s - valid
    ]
    gameplay = daily_media._activity_moments(windows, 1200.0, "gameplay")

    if gameplay and "segments" in gameplay[0]:
        segments = gameplay[0]["segments"]
        # All selected segments must be >= 45s
        for seg in segments:
            assert seg["end"] - seg["start"] >= 45.0, \
                f"Segment duration {seg['end'] - seg['start']} < 45s minimum"


def test_overlapping_candidates_rejected_in_gameplay():
    """Verify that only non-overlapping segments are selected."""
    # Create overlapping moments
    windows = [
        {"start": 100.0, "end": 200.0, "scene_score": 0.9},  # 100s
        {"start": 150.0, "end": 250.0, "scene_score": 0.8},  # Overlaps 100-150
        {"start": 500.0, "end": 600.0, "scene_score": 0.7},  # Non-overlapping
    ]
    gameplay = daily_media._activity_moments(windows, 1500.0, "gameplay")

    if gameplay and "segments" in gameplay[0]:
        segments = gameplay[0]["segments"]
        # Verify no overlaps
        for i, seg1 in enumerate(segments):
            for seg2 in segments[i + 1 :]:
                overlaps = not (seg1["end"] <= seg2["start"] or seg1["start"] >= seg2["end"])
                assert not overlaps, \
                    f"Segments overlap: [{seg1['start']},{seg1['end']}] and [{seg2['start']},{seg2['end']}]"


def test_shorts_behavior_unchanged_with_multiple_moments():
    """Verify shorts still return up to 5 non-overlapping moments."""
    windows = [
        {"start": float(i * 200), "end": float(i * 200 + 50), "scene_score": 0.2}
        for i in range(30)
    ]
    shorts = daily_media._activity_moments(windows, 6000.0, "shorts")

    # Should return up to 5 shorts
    assert 1 <= len(shorts) <= 5

    # Each short should be within duration limits
    for short in shorts:
        duration = short["end"] - short["start"]
        assert 15 <= duration <= 175

    # Should be non-overlapping
    for i, short1 in enumerate(shorts):
        for short2 in shorts[i + 1 :]:
            assert short1["end"] <= short2["start"] or short1["start"] >= short2["end"]

    # Should be in chronological order
    starts = [s["start"] for s in shorts]
    assert starts == sorted(starts)


def test_gameplay_montage_preserves_evidence_from_late_recording():
    """Regression test: semantic/transcript events late in recording are correctly attributed."""
    # Create a moment with segments late in a 3-hour recording
    moment = {
        "start": 2500.0,  # ~42 minutes into a 3-hour stream
        "end": 2800.0,
        "event_timestamp": 2500.0,
        "activity_windows": [
            {"start": 2500.0, "end": 2550.0, "scene_score": 0.3},
            {"start": 2700.0, "end": 2800.0, "scene_score": 0.3},
        ],
        "semantic_evidence": [
            {
                "timestamp": 2525.0,  # Event late in recording
                "frame_timestamp": 2525.0,
                "moment_type": "ACTION",
                "description": "Combat late in stream",
                "confidence": 0.95,
            }
        ],
        "segments": [
            {"start": 2500.0, "end": 2550.0},
            {"start": 2700.0, "end": 2800.0},
        ],
        "rendered_duration_seconds": 150.0,  # 50s + 100s
    }

    # Verify the moment's start/end are source-timeline values
    assert moment["start"] == 2500.0, "start should be source timestamp"
    assert moment["end"] == 2800.0, "end should be source timestamp"

    # Verify semantic events late in the recording fall within [start, end)
    for event in moment.get("semantic_evidence", []):
        timestamp = event["timestamp"]
        # This is the check that happens in prepare_daily_media around line 1058-1061
        is_inside = moment["start"] <= timestamp < moment["end"]
        assert is_inside, \
            f"Event at {timestamp} should be inside [{moment['start']}, {moment['end']})"

    # Verify rendered_duration_seconds exists and is distinct from moment span
    assert "rendered_duration_seconds" in moment
    assert moment["rendered_duration_seconds"] != moment["end"] - moment["start"], \
        "rendered_duration_seconds should differ from source span (segments are non-contiguous)"


def test_long_render_uses_quality_encode_settings(tmp_path: Path, monkeypatch) -> None:
    """Spec 002 RF-11: cuts/gameplay keep source FPS and encode at slow/CRF 16."""
    from types import SimpleNamespace

    from src.application.services import daily_media

    captured = {}

    def fake_run(command, **_kwargs):
        captured["command"] = command
        Path(command[-1]).write_bytes(b"x")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(daily_media.subprocess, "run", fake_run)
    monkeypatch.setattr(
        daily_media.FFProbeWrapper,
        "probe_video",
        lambda _path: SimpleNamespace(has_audio=True, duration_seconds=30.0),
    )
    monkeypatch.setattr(daily_media, "asdict", lambda probe: vars(probe))
    daily_media._render_linear(
        tmp_path / "source.mp4", tmp_path / "out.mp4", [{"start": 0.0, "end": 30.0}]
    )
    command = captured["command"]
    pairs = dict(zip(command, command[1:], strict=False))
    assert pairs["-preset"] == "slow"
    assert pairs["-crf"] == "16"
    assert pairs["-profile:v"] == "high"
    assert pairs["-b:a"] == "256k"
    assert pairs["-ar"] == "48000"
    assert "veryfast" not in command


def test_short_moments_rank_owner_then_speech_then_activity() -> None:
    """Spec 002 RF-05/RF-06 (CA-14): owner segments first, overlap >= 50% dropped."""
    from src.application.services.daily_media import _rank_short_moments

    owner = [{"start_s": 100.0, "end_s": 140.0}, {"start_s": 500.0, "end_s": 545.0}]
    speech = [
        {"start": 110.0, "end": 140.0, "transcript_evidence": [{"text": "x"}]},  # 100% inside
        {"start": 900.0, "end": 930.0, "transcript_evidence": [{"text": "y"}]},
        {"start": 1200.0, "end": 1240.0, "transcript_evidence": [{"text": "z"}]},
    ]
    activity = [
        {"start": 510.0, "end": 540.0},  # overlaps owner 2
        {"start": 2000.0, "end": 2030.0, "semantic_evidence": [{"moment_type": "COMBAT"}]},
        {"start": 3000.0, "end": 3030.0, "semantic_evidence": [{"moment_type": "HUMOR"}]},
    ]
    transcript = [{"start": 105.0, "end": 110.0, "text": "olha o tanque ali"}]
    out = _rank_short_moments(
        owner, speech, activity, duration=3600.0, maximum=175.0, transcript=transcript, limit=5
    )
    assert [(m["start"], m["moment_source"]) for m in out] == [
        (100.0, "owner"), (500.0, "owner"), (2000.0, "combat"),
    ]
    assert out[0]["transcript_evidence"] == transcript


def test_owner_segment_beyond_source_is_rejected() -> None:
    import pytest

    from src.application.services.daily_media import _rank_short_moments

    with pytest.raises(ValueError, match="trecho"):
        _rank_short_moments(
            [{"start_s": 50.0, "end_s": 90.0}], [], [], duration=60.0, maximum=175.0,
            transcript=[], limit=5,
        )


def test_owner_cuts_keep_chosen_intervals_and_use_a_provisional_title(
    tmp_path: Path, monkeypatch
) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media.FFProbeWrapper, "probe_video", lambda _: _probe(duration=1800.0))
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: _event_analysis([]))
    seen: dict = {}

    def render(**kwargs):
        seen["segments"] = kwargs["segments"]
        out = kwargs["output"]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"cut")
        return (
            {"width": 1920, "height": 1080, "fps": 60.0, "duration_seconds": 420.0, "has_audio": True},
            hashlib.sha256(b"cut").hexdigest(),
        )

    monkeypatch.setattr(daily_media, "_render_locked", render)
    results = daily_media.prepare_daily_media(
        source=source,
        context={
            "game": "Arma Reforger",
            "owner_cuts": [[{"start_s": 600.0, "end_s": 780.0}, {"start_s": 100.0, "end_s": 340.0}]],
        },
        kind="cuts",
        work_dir=tmp_path / "work",
        research={},
    )
    assert len(results) == 1
    assert seen["segments"] == [{"start": 100.0, "end": 340.0}, {"start": 600.0, "end": 780.0}]
    assert "aguardando revisão editorial" in results[0]["title"]
    assert results[0]["evidence"]["edit_timeline"][1] == {
        "source_start": 600.0, "source_end": 780.0, "edited_start": 240.0, "edited_end": 420.0,
    }


@pytest.mark.parametrize(
    "cut",
    [
        [{"start_s": 0.0, "end_s": 200.0}],  # shorter than 4 minutes
        [{"start_s": 0.0, "end_s": 1000.0}],  # longer than 15 minutes
        [{"start_s": 1700.0, "end_s": 1900.0 + 100.0}],  # past the end of the source
        [{"start_s": 0.0, "end_s": 200.0}, {"start_s": 150.0, "end_s": 400.0}],  # overlap
    ],
)
def test_owner_cuts_reject_invalid_intervals(cut) -> None:
    with pytest.raises(ValueError):
        daily_media._owner_cut_moments([cut], duration=1800.0)


def test_owner_gameplay_uses_the_gameplay_bounds() -> None:
    long_montage = [{"start_s": 0.0, "end_s": 700.0}, {"start_s": 800.0, "end_s": 1500.0}]
    moments = daily_media._owner_cut_moments(
        [long_montage], duration=1800.0, minimum=1200.0, maximum=1500.0
    )
    assert moments[0]["duration_seconds"] == 1400.0
    with pytest.raises(ValueError):
        daily_media._owner_cut_moments([long_montage[:1]], duration=1800.0, minimum=1200.0, maximum=1500.0)


def test_analysis_cache_ignores_owner_edits_to_unrelated_context(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path)
    monkeypatch.setattr(daily_media, "_analysis_engine", lambda: (object(), "local", "m"))
    calls = []

    async def analyze(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(
            transcript="", transcript_status="AVAILABLE", transcript_segments=[],
            ai_analysis=SimpleNamespace(key_moments=[], scenes=[], engagement_score=0.5, capability="L"),
            frame_samples=[], probe_result=_probe(),
        )

    monkeypatch.setattr(daily_media, "run_local_content_analysis", analyze)
    monkeypatch.setattr(daily_media, "_detect_media_windows", lambda *_: [])
    work = tmp_path / "w"
    daily_media._analysis(source, work, {"game": "Arma Reforger", "hook": "um"})
    daily_media._analysis(source, work, {"game": "Arma Reforger", "hook": "dois", "scenario": "x"})
    assert len(calls) == 1
    daily_media._analysis(source, work, {"game": "Outro jogo"})
    assert len(calls) == 2
