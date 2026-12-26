import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from src.application.services.priority_window_analysis import (
    analyze_priority_windows,
    merged_intervals,
)


def marker(a, b):
    return {
        "start_seconds": a,
        "end_seconds": b,
        "live_id": "live",
        "priority": "OWNER_DISCOVERY_ONLY",
    }


def _render_fixture(args: list[str]) -> None:
    """Bound real fixture rendering on every platform; a missing dependency fails CI."""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "FFmpeg is required for priority-window fixture rendering"
    assert shutil.which("ffprobe"), "FFprobe is required for priority-window verification"
    # File-backed diagnostics avoid Windows timeout cleanup waiting on
    # pipe handles that may have been inherited by a shim descendant.
    with tempfile.TemporaryFile() as stderr:
        try:
            result = subprocess.run(
                [ffmpeg, "-nostdin", "-y", "-v", "error", *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            stderr.seek(0)
            raise AssertionError(
                f"FFmpeg fixture exceeded 90s: {stderr.read().decode(errors='replace')}"
            ) from exc
        stderr.seek(0)
        assert result.returncode == 0, stderr.read().decode(errors="replace")


def test_merge_verified_windows():
    assert merged_intervals(
        [marker(12, 16), marker(3, 8), marker(7, 12), marker(20, 21)], 30, "live"
    ) == [(3, 16), (20, 21)]
    with pytest.raises(ValueError):
        merged_intervals([marker(1, 4)], 30, "other")
    with pytest.raises(ValueError):
        merged_intervals([marker(1, 40)], 30, "live")


def test_partial_source_seeks_and_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("DAILY_VISION_PROVIDER", "local")
    source_path = tmp_path / "fixture.mp4"
    # Test card has two changes, only one in the marked interval.
    _render_fixture(
        [
            "-f",
            "lavfi",
            "-i",
            "color=red:s=160x90:r=10:d=4",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=160x90:r=10:d=4",
            "-f",
            "lavfi",
            "-i",
            "color=green:s=160x90:r=10:d=4",
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            str(source_path),
        ]
    )
    sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    source = {"path": str(source_path), "sha256": sha, "duration_seconds": 12.0}
    context = {"priority_windows": [marker(6, 10), marker(8, 11)], "live_id": "live"}
    raw = analyze_priority_windows(source, tmp_path, context)
    assert raw["analysis_scope"] == "priority_windows"
    assert raw["analyzed_windows"] == [{"start": 6, "end": 11}]
    assert raw["coverage_seconds"] and all(6 <= t < 11 for t in raw["coverage_seconds"])
    assert all(6 <= a["start"] < a["end"] <= 11 for a in raw["activity_windows"])
    assert raw["source_sha256"] == sha
    assert all(Path(f["path"]).is_file() for f in raw["frame_samples"])
    assert not (tmp_path / "analysis" / sha / "analysis.json").exists()
    assert Path(raw["analysis_cache"]).is_file()
    assert analyze_priority_windows(source, tmp_path, context) == raw
    # Validate actual first frame against original timeline: blue at 6s, not red at 0.
    from PIL import Image

    red, green, blue = Image.open(raw["frame_samples"][0]["path"]).convert("RGB").getpixel((40, 40))
    assert blue > 150 and red < 50 and green < 50


def test_bounded_audio_rebased(tmp_path, monkeypatch):
    import wave
    from array import array
    from types import SimpleNamespace

    from src.application.services import priority_window_analysis as mod

    monkeypatch.setenv("DAILY_VISION_PROVIDER", "local")
    path = tmp_path / "audio.mp4"
    # A real, reproducible local media fixture keeps source encoding separate
    # from the actual extraction/analysis under test (see tests/fixtures).
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "priority_window_audio.mp4"
    shutil.copyfile(fixture, path)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (
        "4dd46aef367e7c32d439e90f65c3ff93ac97528fe7c3bfa50b899af4557bd652"
    )
    ffprobe = shutil.which("ffprobe")
    assert ffprobe, "FFprobe is required to validate the real audio fixture"
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,sample_rate,channels,width,height",
                "-of",
                "json",
                str(path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            timeout=30,
            check=False,
        )
        stderr.seek(0)
        assert result.returncode == 0, stderr.read().decode(errors="replace")
        stdout.seek(0)
        metadata = json.load(stdout)
    assert float(metadata["format"]["duration"]) == pytest.approx(12.0, abs=0.01)
    streams = {stream["codec_type"]: stream for stream in metadata["streams"]}
    assert len(metadata["streams"]) == 2
    assert set(streams) == {"video", "audio"}
    assert streams["video"]["codec_name"] == "h264"
    assert (streams["video"]["width"], streams["video"]["height"]) == (160, 90)
    assert streams["audio"]["codec_name"] == "aac"
    assert (int(streams["audio"]["sample_rate"]), streams["audio"]["channels"]) == (16000, 1)

    class SyntheticWhisper:
        def __init__(self, **kwargs):
            pass

        def transcribe(self, audio):
            with wave.open(audio, "rb") as wav:
                samples = array("h", wav.readframes(wav.getnframes()))
                rate = wav.getframerate()
            assert 4.9 < len(samples) / rate < 5.1
            assert max(abs(v) for v in samples[:rate]) < 1000
            assert max(abs(v) for v in samples[rate * 2 : rate * 3]) > 5000
            return SimpleNamespace(
                full_text="fixture only",
                segments=[SimpleNamespace(start_seconds=2.0, end_seconds=3.0, text="fixture only")],
            )

    monkeypatch.setattr(mod, "WhisperTranscriptionService", SyntheticWhisper)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    raw = analyze_priority_windows(
        {"path": str(path), "sha256": sha, "duration_seconds": 12.0},
        tmp_path,
        {"priority_windows": [marker(6, 11)], "live_id": "live", "enable_whisper": True},
    )
    assert raw["transcript_status"] == "AVAILABLE", raw
    assert raw["transcript_segments"] == [{"start": 8.0, "end": 9.0, "text": "fixture only"}]
    assert raw["activity_windows"] and all(
        6 <= row["start"] < row["end"] <= 11 for row in raw["activity_windows"]
    )

    # Different disjoint markers require separate analysis/cache, with no
    # fabricated coverage in the gap. Duration mismatch and disabled provider
    # return None, allowing the caller to choose a truthful fallback.
    source = {"path": str(path), "sha256": sha, "duration_seconds": 12.0}
    context = {"priority_windows": [marker(6, 11)], "live_id": "live"}
    disjoint = {**context, "priority_windows": [marker(1, 3), marker(9, 11)]}
    other = analyze_priority_windows(source, tmp_path, disjoint)
    assert other["analyzed_windows"] == [{"start": 1, "end": 3}, {"start": 9, "end": 11}]
    assert other["coverage_seconds"] and all(
        1 <= t < 3 or 9 <= t < 11 for t in other["coverage_seconds"]
    )
    assert other["analysis_cache"] != raw["analysis_cache"]
    assert analyze_priority_windows({**source, "duration_seconds": 11}, tmp_path, context) is None
    monkeypatch.setenv("DAILY_VISION_PROVIDER", "gemini")
    assert analyze_priority_windows(source, tmp_path, context) is None
