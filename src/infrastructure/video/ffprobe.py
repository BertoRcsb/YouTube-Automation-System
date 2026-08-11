import json
import subprocess
from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)


class FFProbeError(Exception):
    """Raised when FFprobe operation fails."""

    pass


@dataclass
class VideoProbeResult:
    duration_seconds: float
    width: int
    height: int
    fps: float
    codec_video: str
    codec_audio: str
    bitrate_kbps: int
    has_audio: bool


class FFProbeWrapper:
    """Wrapper around FFprobe for video inspection."""

    @staticmethod
    def probe_video(file_path: str) -> VideoProbeResult:
        """Analyze video file with FFprobe."""
        try:
            cmd = [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0,a:0",
                "-show_entries",
                "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate",
                "-of",
                "json",
                file_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                logger.error("ffprobe_failed", error=result.stderr, file=file_path)
                raise FFProbeError(f"FFprobe failed: {result.stderr}")

            data = json.loads(result.stdout)

            video_stream = None
            audio_stream = None

            for stream in data.get("streams", []):
                if stream["codec_type"] == "video" and video_stream is None:
                    video_stream = stream
                elif stream["codec_type"] == "audio" and audio_stream is None:
                    audio_stream = stream

            if not video_stream:
                raise FFProbeError("No video stream found")

            # Parse FPS
            fps_str = video_stream.get("r_frame_rate", "30/1")
            numerator, denominator = map(int, fps_str.split("/"))
            fps = numerator / denominator

            # Parse bitrate
            format_bitrate = data.get("format", {}).get("bit_rate")
            bitrate_kbps = int(format_bitrate) // 1000 if format_bitrate else 0

            return VideoProbeResult(
                duration_seconds=float(data["format"]["duration"]),
                width=video_stream.get("width", 1920),
                height=video_stream.get("height", 1080),
                fps=fps,
                codec_video=video_stream.get("codec_name", "unknown"),
                codec_audio=audio_stream.get("codec_name", "none") if audio_stream else "none",
                bitrate_kbps=bitrate_kbps,
                has_audio=audio_stream is not None,
            )

        except subprocess.TimeoutExpired as e:
            logger.error("ffprobe_timeout", file=file_path)
            raise FFProbeError(f"FFprobe timeout for {file_path}") from e
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            logger.error("ffprobe_parse_error", error=str(e), file=file_path)
            raise FFProbeError(f"Failed to parse FFprobe output: {e}") from e
