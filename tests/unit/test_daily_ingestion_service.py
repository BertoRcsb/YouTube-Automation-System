from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from src.application.services import daily_ingestion
from src.infrastructure.video.ffprobe import FFProbeWrapper, VideoProbeResult


def _probe(
    width: int = 1920, height: int = 1080, *, duration: float = 600, audio: bool = True
) -> VideoProbeResult:
    return VideoProbeResult(
        duration, width, height, 60.0, "h264", "aac" if audio else "none", 12000, audio
    )


@pytest.fixture(autouse=True)
def no_settle_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daily_ingestion.time, "sleep", lambda _: None)


def test_select_prefers_supplied_export_over_higher_resolution_local_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = tmp_path / "session"
    local_dir = session / "source"
    local_dir.mkdir(parents=True)
    supplied = tmp_path / "official-export.mp4"
    local = local_dir / "local.mp4"
    supplied.write_bytes(b"official")
    local.write_bytes(b"local")
    probes = {str(supplied): _probe(), str(local): _probe(3840, 2160)}
    monkeypatch.setattr(FFProbeWrapper, "probe_video", lambda name: probes[name])

    selected = daily_ingestion.select_recording(
        sources=[supplied], session_dir=session, session_id="s1", live_id=None
    )

    assert selected is not None
    assert selected["path"] == str(supplied.resolve())
    assert selected["origin"] == "provided"
    assert selected["codec_video"] == "h264"
    assert selected["codec_audio"] == "aac"


def test_local_fallback_prefers_4k_audio_and_longer_complete_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = tmp_path / "session"
    source_dir = session / "source"
    source_dir.mkdir(parents=True)
    low, four_k = source_dir / "a.mp4", source_dir / "z.mp4"
    low.write_bytes(b"low")
    four_k.write_bytes(b"4k")
    probes = {
        str(low): _probe(1920, 1080, audio=True, duration=3600),
        str(four_k): _probe(3840, 2160, audio=False, duration=3600),
    }
    monkeypatch.setattr(FFProbeWrapper, "probe_video", lambda name: probes[name])

    selected = daily_ingestion.select_recording(
        sources=[], session_dir=session, session_id="s1", live_id=None
    )

    assert selected is not None
    assert selected["path"] == str(four_k.resolve())
    assert (selected["width"], selected["height"], selected["has_audio"]) == (3840, 2160, False)
    assert selected["probe"]["duration_seconds"] == 3600


def test_equal_quality_tie_break_is_canonical_path_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = [tmp_path / name for name in ("b.mp4", "a.mp4")]
    for path in paths:
        path.write_bytes(b"identical")
    monkeypatch.setattr(FFProbeWrapper, "probe_video", lambda _: _probe())

    selected = daily_ingestion.select_recording(
        sources=paths, session_dir=tmp_path / "session", session_id="s1", live_id=None
    )

    assert selected is not None
    assert selected["path"] == str((tmp_path / "a.mp4").resolve())


def test_rejects_file_changed_during_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"before")
    real_digest = daily_ingestion._digest

    def mutate_while_hashing(path: Path) -> str:
        digest = real_digest(path)
        path.write_bytes(b"after changed")
        return digest

    monkeypatch.setattr(daily_ingestion, "_digest", mutate_while_hashing)
    assert daily_ingestion._stable(source) is None


def test_rejects_invalid_duration_and_dimensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = [tmp_path / "duration.mp4", tmp_path / "dimensions.mp4"]
    for source in sources:
        source.write_bytes(b"media")
    values = {str(sources[0]): _probe(duration=0), str(sources[1]): _probe(0, 1080)}
    monkeypatch.setattr(FFProbeWrapper, "probe_video", lambda name: values[name])

    assert (
        daily_ingestion.select_recording(
            sources=sources, session_dir=tmp_path / "session", session_id="s1", live_id=None
        )
        is None
    )


@pytest.mark.skipif(
    not shutil.which("ffprobe") or not shutil.which("ffmpeg"), reason="FFmpeg tools unavailable"
)
def test_real_ffprobe_reads_generated_video_and_audio(tmp_path: Path) -> None:
    video = tmp_path / "probe-fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=3840x2160:r=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=48000",
            "-t",
            "0.5",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    selected = daily_ingestion.select_recording(
        sources=[video], session_dir=tmp_path / "session", session_id="s1", live_id=None
    )

    assert selected is not None
    assert (selected["width"], selected["height"]) == (3840, 2160)
    assert selected["has_audio"] is True
    assert selected["duration_seconds"] == pytest.approx(0.5, abs=0.1)
    assert selected["sha256"] == hashlib.sha256(video.read_bytes()).hexdigest()
