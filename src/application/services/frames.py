"""Extract frames from video files using ffmpeg."""

import subprocess
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


def extract_frame(video_path: str, timestamp: float, out_path: str) -> bool:
    """Extract a single frame from video at the given timestamp (in seconds).

    Args:
        video_path: Path to the input video file
        timestamp: Timestamp in seconds
        out_path: Path to save the extracted frame (JPEG)

    Returns:
        True if extraction succeeded and file exists, False otherwise
    """
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{timestamp:.2f}",
        "-i",
        video_path,
        "-frames:v",
        "1",
        "-vf",
        "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
        "-q:v",
        "2",
        out_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return result.returncode == 0 and Path(out_path).exists()
