"""Real video rendering: apply KEEP segments with ffmpeg (per-segment encode + concat)."""

import os
import subprocess
from dataclasses import asdict
from pathlib import Path

import structlog

from src.infrastructure.video.ffprobe import FFProbeWrapper

logger = structlog.get_logger(__name__)


class RenderError(Exception):
    """Raised when rendering fails."""


def _probe_duration(path: str) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0", path,
        ],
        capture_output=True, text=True, timeout=60,
    )
    try:
        return float(result.stdout.strip())
    except (ValueError, AttributeError):
        return 0.0


def verify_rendered_video(
    path: str,
    expected_min_duration: float = 1.0,
    *,
    expected_width: int | None = None,
    expected_height: int | None = None,
    expected_fps: float | None = None,
) -> dict:
    """Validate a rendered video artifact with FFprobe."""
    out = Path(path)
    if not out.exists():
        raise RenderError(f"rendered file missing: {path}")
    if out.stat().st_size <= 0:
        raise RenderError(f"rendered file is empty: {path}")

    probe = FFProbeWrapper.probe_video(str(out))
    if probe.duration_seconds < expected_min_duration:
        raise RenderError(
            f"rendered duration too short: {probe.duration_seconds:.2f}s < {expected_min_duration:.2f}s"
        )
    if probe.width <= 0 or probe.height <= 0:
        raise RenderError("rendered video has invalid resolution")
    if not probe.has_audio:
        raise RenderError("rendered video has no audio stream")
    if expected_width is not None and probe.width != expected_width:
        raise RenderError(
            f"rendered width changed: {probe.width} != expected {expected_width}"
        )
    if expected_height is not None and probe.height != expected_height:
        raise RenderError(
            f"rendered height changed: {probe.height} != expected {expected_height}"
        )
    if expected_fps is not None and abs(probe.fps - expected_fps) > 0.05:
        raise RenderError(
            f"rendered fps changed: {probe.fps:.3f} != expected {expected_fps:.3f}"
        )

    data = asdict(probe)
    data["size_bytes"] = out.stat().st_size
    data["path"] = str(out)
    return data


def _codec_args() -> list[str]:
    codec = os.getenv("FFMPEG_VIDEO_CODEC", "libx264")
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
    crf = os.getenv("FFMPEG_CRF", "18")
    preset = os.getenv("FFMPEG_PRESET", "veryfast")
    return ["-c:v", "libx264", "-crf", crf, "-preset", preset]


def _encode_segment(input_file: str, start: float, end: float, out_path: str, codec_args: list[str]) -> None:
    duration = max(end - start, 0.1)
    timeout = max(900, int(duration * 120))
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
        "-i", input_file,
        *codec_args,
        "-c:a", "aac", "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RenderError(f"segment encode failed: {result.stderr[-800:]}")


def render_edit_plan(
    input_file: str,
    output_file: str,
    keep_segments: list[tuple[float, float]],
    work_dir: str,
) -> str:
    """Render KEEP segments into a single output file. Resumable per segment.

    Returns the path of the rendered file.
    """
    if not keep_segments:
        raise RenderError("no keep segments provided")

    segments = sorted([(float(s), float(e)) for s, e in keep_segments if e - s >= 2.0])
    if not segments:
        raise RenderError("all keep segments shorter than 2s")

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    codec_args = _codec_args()

    seg_paths: list[str] = []
    for i, (start, end) in enumerate(segments):
        seg_path = str(work / f"seg_{i:04d}.mp4")
        expected = end - start
        if Path(seg_path).exists() and abs(_probe_duration(seg_path) - expected) <= 1.5:
            logger.info("render_segment_cached", index=i)
            seg_paths.append(seg_path)
            continue
        logger.info("render_segment_start", index=i, start=start, end=end)
        try:
            _encode_segment(input_file, start, end, seg_path, codec_args)
        except RenderError:
            if codec_args[1] == "h264_nvenc":
                logger.warning("nvenc_failed_fallback_libx264", index=i)
                _encode_segment(input_file, start, end, seg_path, ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast"])
            else:
                raise
        seg_paths.append(seg_path)

    list_file = work / "concat_list.txt"
    lines = []
    for p in seg_paths:
        escaped = str(Path(p).resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text("\n".join(lines) + "\n")

    Path(output_file).parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", output_file],
        capture_output=True, text=True, timeout=1800,
    )
    if result.returncode != 0:
        raise RenderError(f"concat failed: {result.stderr[-800:]}")

    logger.info("render_complete", output_file=output_file, segments=len(seg_paths))
    return output_file
