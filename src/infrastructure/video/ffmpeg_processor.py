import subprocess
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


class FFMpegError(Exception):
    """Raised when FFmpeg operation fails."""

    pass


class FFMpegProcessor:
    """Wrapper around FFmpeg for video processing."""

    @staticmethod
    def extract_frames(
        input_file: str,
        output_dir: str,
        interval_seconds: float = 5.0,
        max_frames: int = 100,
    ) -> list[str]:
        """
        Extract frames from video at regular intervals.

        Args:
            input_file: Path to input video
            output_dir: Directory to save frames
            interval_seconds: Interval between frames
            max_frames: Maximum number of frames to extract

        Returns:
            List of extracted frame file paths
        """
        try:
            Path(output_dir).mkdir(parents=True, exist_ok=True)

            # Calculate fps filter
            fps = 1.0 / interval_seconds

            output_pattern = str(Path(output_dir) / "frame_%04d.jpg")

            cmd = [
                "ffmpeg",
                "-i",
                input_file,
                "-vf",
                f"fps={fps},scale=320:-1",
                "-vframes",
                str(max_frames),
                output_pattern,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if result.returncode != 0:
                logger.error("ffmpeg_failed", error=result.stderr)
                raise FFMpegError(f"FFmpeg failed: {result.stderr}")

            # List extracted frames
            output_path = Path(output_dir)
            frames = sorted(output_path.glob("frame_*.jpg"))

            logger.info("frames_extracted", count=len(frames), output_dir=output_dir)
            return [str(f) for f in frames]

        except subprocess.TimeoutExpired as e:
            logger.error("ffmpeg_timeout", input_file=input_file)
            raise FFMpegError(f"FFmpeg timeout for {input_file}") from e
        except Exception as e:
            logger.error("ffmpeg_error", error=str(e))
            raise FFMpegError(f"FFmpeg error: {e}") from e

    @staticmethod
    def extract_audio(
        input_file: str,
        output_file: str,
        output_format: str = "wav",
    ) -> str:
        """
        Extract audio track from video.

        Args:
            input_file: Path to input video
            output_file: Path to output audio file
            format: Audio format (wav, mp3, etc)

        Returns:
            Path to extracted audio
        """
        try:
            Path(output_file).parent.mkdir(parents=True, exist_ok=True)

            cmd = [
                "ffmpeg",
                "-i",
                input_file,
                "-vn",
                "-acodec",
                "pcm_s16le" if output_format == "wav" else "libmp3lame",
                "-ar",
                "16000",
                output_file,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if result.returncode != 0:
                logger.error("ffmpeg_audio_failed", error=result.stderr)
                raise FFMpegError(f"FFmpeg audio extraction failed: {result.stderr}")

            logger.info("audio_extracted", output_file=output_file)
            return output_file

        except subprocess.TimeoutExpired as e:
            logger.error("ffmpeg_timeout", input_file=input_file)
            raise FFMpegError(f"FFmpeg timeout for {input_file}") from e
        except Exception as e:
            logger.error("ffmpeg_error", error=str(e))
            raise FFMpegError(f"FFmpeg error: {e}") from e

    @staticmethod
    def get_duration(input_file: str) -> float:
        """Get video duration in seconds."""
        from src.infrastructure.video.ffprobe import FFProbeWrapper

        result = FFProbeWrapper.probe_video(input_file)
        return result.duration_seconds
