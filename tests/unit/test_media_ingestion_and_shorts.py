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
    assert "crop=1080:1920" in " ".join(manifest["command"])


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
