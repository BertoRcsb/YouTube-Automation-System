"""Measured perceptual checks for rendered Shorts.

These replace hand-typed QC booleans with numbers a machine can defend.
Nothing in this module performs a remote write.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image

SHARPNESS_MIN_RATIO = 0.55
AUDIO_MIN_LUFS = -30.0
AUDIO_MAX_LUFS = -6.0
AUDIO_MAX_TRUE_PEAK_DBTP = -0.1
AUDIO_MAX_SILENCE_RATIO = 0.5
_SILENCE_NOISE_DB = -50
_SILENCE_MIN_SECONDS = 0.5

_LAPLACIAN = np.array([[0.0, 1.0, 0.0], [1.0, -4.0, 1.0], [0.0, 1.0, 0.0]], dtype=np.float64)
_LUFS_PATTERN = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", re.MULTILINE)
_PEAK_PATTERN = re.compile(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", re.MULTILINE)
_SILENCE_PATTERN = re.compile(r"silence_duration:\s*(\d+(?:\.\d+)?)")


class PerceptualQcError(RuntimeError):
    """Raised when a measurement cannot be taken at all."""


@dataclass(frozen=True)
class SharpnessMeasurement:
    source_variance: float
    render_variance: float
    ratio: float
    min_ratio: float
    acceptable: bool

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class AudioMeasurement:
    has_audio: bool
    integrated_lufs: float | None
    true_peak_dbtp: float | None
    silence_ratio: float
    duration_seconds: float
    acceptable: bool
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["reasons"] = list(self.reasons)
        return payload


def _run(command: list[str]) -> str:
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=600, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PerceptualQcError(f"could not run {command[0]}: {exc}") from exc
    return f"{completed.stdout}\n{completed.stderr}"


def _laplacian_variance(path: str | Path, *, size: tuple[int, int] | None = None) -> float:
    try:
        image = Image.open(Path(path)).convert("L")
    except OSError as exc:
        raise PerceptualQcError(f"could not read frame: {path}") from exc
    if size is not None and image.size != size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    data = np.asarray(image, dtype=np.float64)
    if data.ndim != 2 or min(data.shape) < 3:
        raise PerceptualQcError(f"frame is too small to measure: {path}")
    padded = np.pad(data, 1, mode="edge")
    response = np.zeros_like(data)
    for row in range(3):
        for column in range(3):
            weight = _LAPLACIAN[row, column]
            if weight:
                response += (
                    weight * padded[row : row + data.shape[0], column : column + data.shape[1]]
                )
    return float(response.var())


def measure_sharpness(
    source_frame: str | Path,
    render_frame: str | Path,
    *,
    min_ratio: float = SHARPNESS_MIN_RATIO,
) -> SharpnessMeasurement:
    """Compare Laplacian variance of the render against the same-size source frame."""
    try:
        with Image.open(Path(render_frame)) as handle:
            target_size = handle.size
    except OSError as exc:
        raise PerceptualQcError(f"could not read frame: {render_frame}") from exc
    source_variance = _laplacian_variance(source_frame, size=target_size)
    render_variance = _laplacian_variance(render_frame)
    if source_variance <= 0.0:
        raise PerceptualQcError(f"source frame carries no detail: {source_frame}")
    ratio = render_variance / source_variance
    return SharpnessMeasurement(
        source_variance=round(source_variance, 4),
        render_variance=round(render_variance, 4),
        ratio=round(ratio, 4),
        min_ratio=min_ratio,
        acceptable=bool(ratio >= min_ratio),
    )


def _media_duration(media_path: str | Path, *, ffprobe: str = "ffprobe") -> float:
    output = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(media_path),
        ]
    )
    for token in output.split():
        try:
            return float(token)
        except ValueError:
            continue
    raise PerceptualQcError(f"could not read duration: {media_path}")


def measure_audio(media_path: str | Path, *, ffmpeg: str = "ffmpeg") -> AudioMeasurement:
    """Measure loudness, true peak and silence share of the rendered audio."""
    path = Path(media_path)
    if not path.is_file():
        raise PerceptualQcError(f"media is missing: {path}")
    duration = _media_duration(path)
    loudness_output = _run(
        [
            ffmpeg,
            "-nostats",
            "-i",
            str(path),
            "-map",
            "0:a",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ]
    )
    silence_output = _run(
        [
            ffmpeg,
            "-nostats",
            "-i",
            str(path),
            "-map",
            "0:a",
            "-af",
            f"silencedetect=noise={_SILENCE_NOISE_DB}dB:d={_SILENCE_MIN_SECONDS}",
            "-f",
            "null",
            "-",
        ]
    )
    lufs_matches = _LUFS_PATTERN.findall(loudness_output)
    peak_matches = _PEAK_PATTERN.findall(loudness_output)
    integrated = float(lufs_matches[-1]) if lufs_matches else None
    true_peak = float(peak_matches[-1]) if peak_matches else None
    silent_seconds = sum(float(value) for value in _SILENCE_PATTERN.findall(silence_output))
    silence_ratio = round(silent_seconds / duration, 4) if duration > 0 else 1.0
    has_audio = integrated is not None

    reasons: list[str] = []
    if not has_audio:
        reasons.append("no audio stream measured")
    else:
        if integrated is not None and not AUDIO_MIN_LUFS <= integrated <= AUDIO_MAX_LUFS:
            reasons.append(
                f"integrated loudness {integrated} LUFS outside "
                f"[{AUDIO_MIN_LUFS}, {AUDIO_MAX_LUFS}]"
            )
        if true_peak is None:
            reasons.append("true peak not reported")
        elif true_peak > AUDIO_MAX_TRUE_PEAK_DBTP:
            reasons.append(f"true peak {true_peak} dBFS exceeds {AUDIO_MAX_TRUE_PEAK_DBTP}")
        if silence_ratio > AUDIO_MAX_SILENCE_RATIO:
            reasons.append(f"silence ratio {silence_ratio} exceeds {AUDIO_MAX_SILENCE_RATIO}")
    return AudioMeasurement(
        has_audio=has_audio,
        integrated_lufs=integrated,
        true_peak_dbtp=true_peak,
        silence_ratio=silence_ratio,
        duration_seconds=round(duration, 3),
        acceptable=not reasons,
        reasons=tuple(reasons),
    )
