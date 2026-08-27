import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class FrameSample:
    path: str
    timestamp_seconds: float
    source_width: int | None = None
    source_height: int | None = None


class FFMpegError(Exception):
    """Raised when FFmpeg operation fails."""

    pass


class FFMpegProcessor:
    """Wrapper around FFmpeg for video processing."""

    @staticmethod
    def extract_frames(
        input_file: str,
        output_dir: str,
        interval_seconds: float | None = None,
        max_frames: int = 100,
        video_duration: float | None = None,
        probe_result=None,
    ) -> tuple[list[FrameSample], float]:
        """
        Extract frames from video at regular intervals.

        Ensures ≥95% duration coverage by calculating interval dynamically.
        For 4K videos, creates a temporary proxy ≤1280x720 for analysis.

        Args:
            input_file: Path to input video
            output_dir: Directory to save frames
            interval_seconds: Interval between frames. If None, calculated from duration
            max_frames: Maximum number of frames to extract
            video_duration: Video duration in seconds (auto-probed if None)
            probe_result: FFProbeResult with video metadata (auto-probed if None)

        Returns:
            Tuple of (list of extracted frame file paths, actual interval_seconds used).
            Callers that need the real interval for downstream analysis (e.g. mapping
            frame index -> timestamp) MUST use the returned interval instead of
            re-guessing it, since it varies with video duration and max_frames.
        """
        try:
            Path(output_dir).mkdir(parents=True, exist_ok=True)

            # Auto-probe if not provided
            if probe_result is None:
                from src.infrastructure.video.ffprobe import FFProbeWrapper
                probe_result = FFProbeWrapper.probe_video(input_file)

            if video_duration is None:
                video_duration = probe_result.duration_seconds

            # Determine source for frame extraction (proxy for 4K, original otherwise)
            analysis_source = input_file
            is_4k = probe_result.width >= 3840 or probe_result.height >= 2160

            if is_4k:
                # Create 4K proxy at ≤1280x720 for analysis
                # Store proxy in parent directory (sibling of frames/)
                proxy_path = Path(output_dir).parent / "proxy_video.mp4"
                proxy_path.parent.mkdir(parents=True, exist_ok=True)
                logger.info("creating_4k_proxy", source_resolution=f"{probe_result.width}x{probe_result.height}", target="1280x720")

                # Create proxy video scaled to 1280x720
                proxy_cmd = [
                    "ffmpeg",
                    "-i",
                    input_file,
                    "-vf",
                    "scale=1280:720:force_original_aspect_ratio=decrease",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "23",
                    "-c:a",
                    "aac",
                    str(proxy_path),
                ]
                result = subprocess.run(proxy_cmd, capture_output=True, text=True, timeout=600)
                if result.returncode != 0:
                    logger.warning("proxy_creation_failed_using_original", error=result.stderr)
                else:
                    analysis_source = str(proxy_path)
                    logger.info("4k_proxy_created", path=proxy_path)

            # Calculate interval to ensure ≥95% coverage
            if interval_seconds is None:
                # interval = duration / (max_frames - 1) ensures last_frame >= duration * 0.95
                if max_frames > 1:
                    interval_seconds = video_duration / (max_frames - 1)
                else:
                    interval_seconds = video_duration / 2

            # Calculate fps filter
            fps = 1.0 / interval_seconds

            output_pattern = str(Path(output_dir) / "frame_%04d.jpg")

            cmd = [
                "ffmpeg",
                "-i",
                analysis_source,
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

            # List extracted frames and attach the extraction timestamp once here.
            output_path = Path(output_dir)
            frames = sorted(output_path.glob("frame_*.jpg"))
            frame_samples = []
            for frame in frames:
                timestamp_seconds = FFMpegProcessor._timestamp_from_frame_name(
                    frame.name,
                    interval_seconds=interval_seconds,
                    video_duration=video_duration,
                    frame_count=len(frames),
                )
                frame_samples.append(
                    FrameSample(
                        path=str(frame),
                        timestamp_seconds=timestamp_seconds,
                        source_width=getattr(probe_result, "width", None),
                        source_height=getattr(probe_result, "height", None),
                    )
                )

            logger.info("frames_extracted", count=len(frames), output_dir=output_dir)
            return frame_samples, interval_seconds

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

    @staticmethod
    def _timestamp_from_frame_name(
        frame_name: str,
        *,
        interval_seconds: float,
        video_duration: float,
        frame_count: int,
    ) -> float:
        """Recover the real extraction timestamp from FFmpeg's frame numbering.

        FFmpeg emits frame_%04d.jpg in extraction order. The timestamp must
        be derived once at extraction time and then carried forward unchanged.
        """
        stem = Path(frame_name).stem
        suffix = stem.split("_")[-1]
        try:
            frame_number = int(suffix)
        except ValueError:
            frame_number = 1
        index = max(frame_number - 1, 0)
        if frame_count > 1:
            return min(float(index) * float(interval_seconds), float(video_duration))
        return min(float(video_duration), float(interval_seconds))
