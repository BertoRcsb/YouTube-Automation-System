import json
import subprocess
from pathlib import Path

import pytest

from src.application.services.media_ingestion import IngestionError, MediaIngestionService
from src.application.services.shorts_renderer import ShortsRenderer, ShortsRenderError
from src.infrastructure.video.ffprobe import VideoProbeResult


def _probe(width: int = 3840, height: int = 2160) -> VideoProbeResult:
    return VideoProbeResult(30.0, width, height, 60.0, "h264", "aac", 40000, True)


def test_ps5_ingestion_is_checksum_deduplicated(tmp_path: Path) -> None:
    source = tmp_path / "PS5_20260831.mp4"
    source.write_bytes(b"real-video-bytes")
    service = MediaIngestionService(tmp_path / "storage", probe=lambda _: _probe())

    first = service.ingest(source, source_kind="ps5_export", settle_seconds=0)
    second = service.ingest(source, source_kind="ps5_export", settle_seconds=0)

    assert first.duplicate is False
    assert second.duplicate is True
    assert first.asset_path == second.asset_path
    manifest = json.loads(Path(first.manifest_path).read_text(encoding="utf-8"))
    assert manifest["source_kind"] == "ps5_export"
    assert manifest["remote_write"] is False
    assert manifest["probe"]["height"] == 2160


def test_ingestion_rejects_file_that_changes_during_settle(tmp_path: Path) -> None:
    source = tmp_path / "recording.mp4"
    source.write_bytes(b"partial")

    def mutate(_: float) -> None:
        source.write_bytes(b"partial-more")

    service = MediaIngestionService(tmp_path / "storage", probe=lambda _: _probe(), sleep=mutate)
    with pytest.raises(IngestionError, match="still changing"):
        service.ingest(source, settle_seconds=1)


def test_short_dry_run_writes_manifest_without_running_ffmpeg(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    called = False

    def runner(*args, **kwargs):
        nonlocal called
        called = True
        return subprocess.CompletedProcess(args, 0, "", "")

    result = ShortsRenderer(runner=runner, probe=lambda _: _probe()).render(
        source, tmp_path / "short.mp4", start_seconds=4, end_seconds=24
    )

    assert result.dry_run is True
    assert called is False
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["format"]["aspect_ratio"] == "9:16"
    assert manifest["published"] is False
    assert "scale=1080:-2:force_original_aspect_ratio=decrease" in " ".join(manifest["command"])
    assert "pad=1080:1920" in " ".join(manifest["command"])


def test_short_execute_verifies_vertical_output(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")

    def runner(command, **kwargs):
        Path(command[-1]).write_bytes(b"rendered")
        return subprocess.CompletedProcess(command, 0, "", "")

    result = ShortsRenderer(runner=runner, probe=lambda _: _probe(1080, 1920)).render(
        source,
        tmp_path / "short.mp4",
        start_seconds=0,
        end_seconds=30,
        dry_run=False,
    )
    assert result.probe is not None
    assert result.probe["width"] == 1080


def test_short_rejects_overlong_candidate(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    with pytest.raises(ShortsRenderError, match="exceeds"):
        ShortsRenderer(probe=lambda _: _probe()).render(
            source, tmp_path / "short.mp4", start_seconds=0, end_seconds=61
        )


def test_short_rejects_upscaled_low_resolution_source(tmp_path: Path) -> None:
    source = tmp_path / "144p.mp4"
    source.write_bytes(b"video")
    with pytest.raises(ShortsRenderError, match="below required 720"):
        ShortsRenderer(probe=lambda _: _probe(256, 144)).render(
            source, tmp_path / "short.mp4", start_seconds=0, end_seconds=20
        )


def test_short_uses_honest_720x1280_canvas_for_native_720p_source(tmp_path: Path) -> None:
    source = tmp_path / "source-720p.mp4"
    source.write_bytes(b"video")

    result = ShortsRenderer(probe=lambda _: _probe(1280, 720)).render(
        source, tmp_path / "short.mp4", start_seconds=0, end_seconds=20
    )

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["format"]["width"] == 720
    assert manifest["format"]["height"] == 1280
    assert manifest["format"]["upscaled"] is False
    assert "scale=720:-2:force_original_aspect_ratio=decrease" in " ".join(result.command)
    assert "pad=720:1280" in " ".join(result.command)


def test_honest_graphic_preserves_complete_horizontal_gameplay_rect(tmp_path: Path) -> None:
    source = tmp_path / "source-1080p.mp4"
    source.write_bytes(b"video")

    result = ShortsRenderer(probe=lambda _: _probe(1920, 1080)).render(
        source, tmp_path / "short.mp4", start_seconds=0, end_seconds=20
    )
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))

    assert manifest["layout_mode"] == "honest_graphic"
    assert manifest["retained_fov_percent"] == 100.0
    assert manifest["no_crop"] is True
    assert manifest["gameplay_rect"] == {"x": 0, "y": 656, "width": 1080, "height": 608}
    assert "scale=1080:-2:force_original_aspect_ratio=decrease" in " ".join(result.command)
    assert "pad=1080:1920" in " ".join(result.command)


def test_center_crop_remains_available_to_generic_renderer(tmp_path: Path) -> None:
    source = tmp_path / "generic.mp4"
    source.write_bytes(b"video")

    result = ShortsRenderer(probe=lambda _: _probe(1920, 1080)).render(
        source,
        tmp_path / "generic-short.mp4",
        start_seconds=0,
        end_seconds=20,
        layout_mode="center_crop",
    )

    assert "crop=1080:1920" in " ".join(result.command)


def test_short_command_has_subtitles_hook_cta_and_loudness(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    subtitles = tmp_path / "captions.srt"
    subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nContato!\n")
    result = ShortsRenderer(probe=lambda _: _probe()).render(
        source,
        tmp_path / "short.mp4",
        start_seconds=0,
        end_seconds=20,
        subtitles_path=subtitles,
        hook_text="CONTATO!",
        cta_text="Inscreva-se",
    )
    command = " ".join(result.command)
    assert "subtitles=" in command
    assert "between(t,0,1.5)" in command
    assert "Inscreva-se" in command
    assert "loudnorm=I=-14:TP=-1" in command
