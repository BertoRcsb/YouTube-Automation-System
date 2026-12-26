"""Generate synthetic test videos using ffmpeg lavfi."""

import subprocess
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


class SyntheticVideoError(Exception):
    """Raised when synthetic video generation fails."""


def generate_test_video(
    output_path: str,
    duration_seconds: float = 3.0,
    width: int = 3840,
    height: int = 2160,
    fps: int = 30,
) -> str:
    """
    Generate a synthetic test video with ffmpeg lavfi.

    Creates a video with:
    - Procedurally generated video (color pattern with noise)
    - Procedurally generated audio (sine wave tone)
    - Specified resolution and duration
    - H.264 codec with AAC audio

    Args:
        output_path: Path to save the generated video
        duration_seconds: Duration of the video (2-10 seconds recommended)
        width: Video width in pixels (default 4K: 3840)
        height: Video height in pixels (default 4K: 2160)
        fps: Frames per second (default 30)

    Returns:
        Path to the generated video file

    Raises:
        SyntheticVideoError: If generation fails
    """
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Create procedurally generated video with testsrc pattern
    # testsrc generates a test pattern with color and timing information
    video_filter = f"testsrc=s={width}x{height}:d={duration_seconds}:r={fps}"

    # Create procedurally generated audio (sine wave 440 Hz)
    audio_filter = f"sine=f=440:d={duration_seconds}"

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        video_filter,
        "-f",
        "lavfi",
        "-i",
        audio_filter,
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output),
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
        )

        if result.returncode != 0:
            logger.error("synthetic_video_generation_failed", error=result.stderr)
            raise SyntheticVideoError(f"Failed to generate synthetic video: {result.stderr[-500:]}")

        if not output.exists() or output.stat().st_size == 0:
            raise SyntheticVideoError(f"Generated video file is missing or empty: {output_path}")

        logger.info(
            "synthetic_video_generated",
            output=str(output),
            duration=duration_seconds,
            resolution=f"{width}x{height}",
            size_bytes=output.stat().st_size,
        )
        return str(output)

    except subprocess.TimeoutExpired as e:
        logger.error("synthetic_video_timeout")
        raise SyntheticVideoError("Synthetic video generation timed out") from e
    except Exception as e:
        logger.error("synthetic_video_error", error=str(e))
        raise SyntheticVideoError(f"Unexpected error: {e}") from e
