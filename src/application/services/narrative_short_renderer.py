"""Render all verified narrative intervals to a local-only native vertical draft."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from src.infrastructure.video.binaries import media_binary
from src.infrastructure.video.ffprobe import FFProbeWrapper

WIDTH, HEIGHT = 1080, 1920


class NarrativeRenderError(RuntimeError):
    """The verified plan still requires local render/review."""


def _run(binary, args, timeout):
    try:
        result = subprocess.run(
            [media_binary(binary), *args], capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NarrativeRenderError(f"Media command unavailable or timed out: {exc}") from exc
    if result.returncode:
        raise NarrativeRenderError(f"Media command failed: {result.stderr[-800:]}")
    return result.stderr if binary == "ffmpeg" else result.stdout


def _streams(path):
    raw = _run("ffprobe", ["-v", "error", "-show_streams", "-of", "json", str(path)], 30)
    try:
        streams = json.loads(raw)["streams"]
        return tuple(
            next(s for s in streams if s["codec_type"] == kind) for kind in ("video", "audio")
        )
    except (ValueError, KeyError, RuntimeError, TypeError) as exc:
        raise NarrativeRenderError("Video and original audio streams required") from exc


def native_crop(probe):
    if (
        probe.width < WIDTH
        or probe.height < HEIGHT
        or not probe.has_audio
        or not 0 < probe.fps <= 60
    ):
        raise NarrativeRenderError("Source lacks native 1080x1920, audio or supported frame rate")
    return {
        "x": ((probe.width - WIDTH) // 2) & ~1,
        "y": ((probe.height - HEIGHT) // 2) & ~1,
        "width": WIDTH,
        "height": HEIGHT,
    }


def _duration(segments, source_duration):
    previous = total = 0.0
    for segment in segments:
        a, b = segment["start"], segment["end"]
        if not (math.isfinite(a) and math.isfinite(b) and previous <= a < b <= source_duration):
            raise NarrativeRenderError("Invalid, overlapping or out-of-order source intervals")
        total += b - a
        previous = b
    if not 0 < total <= 60:
        raise NarrativeRenderError("Verified timeline exceeds 60 seconds or is empty")
    return total


def verify_narrative_render(path, source_probe, segments):
    expected = _duration(segments, source_probe.duration_seconds)
    video, audio = _streams(path)
    probe = FFProbeWrapper.probe_video(str(path))
    tolerance = max(0.12, (len(segments) + 1) / source_probe.fps + 0.06)
    if (
        (probe.width, probe.height) != (WIDTH, HEIGHT)
        or not probe.has_audio
        or not 0 < probe.fps <= min(source_probe.fps + 0.05, 60.0)
        or not 0 < probe.duration_seconds <= 60
        or abs(probe.duration_seconds - expected) > tolerance
        or video.get("sample_aspect_ratio") != "1:1"
    ):
        raise NarrativeRenderError(
            "Output dimensions, FPS, aspect ratio or duration did not verify"
        )
    try:
        if any(
            abs(float(stream["duration"]) - expected) > tolerance
            or abs(float(stream.get("start_time", 0))) > tolerance
            for stream in (video, audio)
        ):
            raise NarrativeRenderError("Edited video or original audio duration did not verify")
    except (ValueError, KeyError, TypeError) as exc:
        raise NarrativeRenderError("Stream timing unavailable") from exc
    # Fully decode video and audio; sample active bounds at 4 fps. Dark and
    # ambiguous frames stay blocked rather than being represented as valid crop.
    diagnostics = _run(
        "ffmpeg",
        [
            "-nostdin",
            "-hide_banner",
            "-v",
            "info",
            "-xerror",
            "-threads",
            "2",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-vf",
            "fps=4,cropdetect=limit=0.08:round=2:reset=1:skip=0",
            "-f",
            "null",
            "-",
        ],
        300,
    )
    bounds = [(int(w), int(h)) for w, h in re.findall(r"crop=(-?\d+):(-?\d+):", diagnostics)]
    if not bounds or any(w < 864 or h < 1536 for w, h in bounds):
        raise NarrativeRenderError("Severe letterbox, dark frame or unverified active bounds")
    return {
        "expected_duration": expected,
        "decoded_full": True,
        "active_bounds_samples": len(bounds),
        "audio": "original_only",
        "framing_review_required": True,
    }


def render_narrative_short(source: Path, output: Path, segments, source_probe):
    """Hard cuts in verified order, preserving only source audio and native pixels."""
    crop = native_crop(source_probe)
    total = _duration(segments, source_probe.duration_seconds)
    v, _ = _streams(source)
    if (
        v.get("sample_aspect_ratio") not in ("1:1", None)
        or any("rotation" in side for side in v.get("side_data_list", []))
        or (v.get("width"), v.get("height")) != (source_probe.width, source_probe.height)
    ):
        raise NarrativeRenderError("Source pixel aspect ratio or rotation unsupported")
    if output.exists() or source.resolve() == output.resolve():
        raise NarrativeRenderError("Refusing to overwrite an existing media asset")
    command = [
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-xerror",
        "-n",
        "-filter_complex_threads",
        "1",
    ]
    filters = []
    for idx, segment in enumerate(segments):
        length = segment["end"] - segment["start"]
        command += [
            "-threads",
            "1",
            "-noautorotate",
            "-ss",
            f"{segment['start']:.9f}",
            "-t",
            f"{length:.9f}",
            "-i",
            str(source),
        ]
        filters += [
            f"[{idx}:v:0]crop={WIDTH}:{HEIGHT}:{crop['x']}:{crop['y']},"
            f"setsar=1,setpts=PTS-STARTPTS[v{idx}]",
            f"[{idx}:a:0]asetpts=PTS-STARTPTS[a{idx}]",
        ]
    filters.append(
        "".join(f"[v{i}][a{i}]" for i in range(len(segments)))
        + f"concat=n={len(segments)}:v=1:a=1[v][a]"
    )
    command += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-map_metadata",
        "-1",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-preset",
        "fast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-fps_mode",
        "vfr",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-movflags",
        "+faststart",
    ]
    offset = 0.0
    timeline = []
    for segment in segments:
        length = segment["end"] - segment["start"]
        timeline.append(
            {
                "source_start": segment["start"],
                "source_end": segment["end"],
                "edited_start": offset,
                "edited_end": offset + length,
            }
        )
        offset += length
    # Render into a fresh private temporary directory. Atomic hard-link avoids
    # clobbering (or deleting) an asset created concurrently at the destination.
    with TemporaryDirectory(prefix=".narrative-render-", dir=output.parent) as tmp:
        staged = Path(tmp) / "render.mp4"
        _run("ffmpeg", [*command, str(staged)], max(300, math.ceil(total * 40)))
        details = verify_narrative_render(staged, source_probe, segments)
        try:
            os.link(staged, output)
        except OSError as exc:
            raise NarrativeRenderError(
                "Could not commit draft without overwriting an asset"
            ) from exc
        return {
            **details,
            "source_crop": crop,
            "layout_mode": "native_crop",
            "edit_timeline": timeline,
            "upscaled": False,
            "published": False,
        }
