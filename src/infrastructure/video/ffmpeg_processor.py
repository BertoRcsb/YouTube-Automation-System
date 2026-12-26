import math
import os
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
    def _valid_analysis_proxy(path: Path, source_duration: float) -> bool:
        """Only reuse a complete, probeable proxy covering the source duration."""
        if not path.is_file() or path.stat().st_size <= 0:
            return False
        try:
            from src.infrastructure.video.ffprobe import FFProbeWrapper

            probe = FFProbeWrapper.probe_video(str(path))
        except Exception:
            return False
        return (
            0 < probe.width <= 1280
            and 0 < probe.height <= 720
            and abs(float(probe.duration_seconds) - float(source_duration)) <= 2.0
        )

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
                # Create an analysis-only proxy. Write to a temporary file and
                # rename only after ffprobe validates it, so an interrupted run
                # can never leave a corrupt proxy that a retry mistakes as valid.
                proxy_path = Path(output_dir).parent / "proxy_video.mp4"
                temporary_proxy = proxy_path.with_name("proxy_video.partial.mp4")
                proxy_path.parent.mkdir(parents=True, exist_ok=True)
                if FFMpegProcessor._valid_analysis_proxy(proxy_path, video_duration):
                    analysis_source = str(proxy_path)
                    logger.info("4k_proxy_reused", path=proxy_path)
                else:
                    logger.info(
                        "creating_4k_proxy",
                        source_resolution=f"{probe_result.width}x{probe_result.height}",
                        target="1280x720@2fps",
                    )
                    proxy_cmd = [
                        "ffmpeg",
                        "-y",
                        "-i",
                        input_file,
                        "-vf",
                        "fps=2,scale=1280:720:force_original_aspect_ratio=decrease",
                        "-an",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        "-crf",
                        "28",
                        "-pix_fmt",
                        "yuv420p",
                        "-movflags",
                        "+faststart",
                        str(temporary_proxy),
                    ]
                    result = subprocess.run(proxy_cmd, capture_output=True, text=True, timeout=3600)
                    if result.returncode != 0 or not FFMpegProcessor._valid_analysis_proxy(
                        temporary_proxy, video_duration
                    ):
                        logger.warning(
                            "proxy_creation_failed_using_original",
                            error=result.stderr[-1200:],
                        )
                    else:
                        os.replace(temporary_proxy, proxy_path)
                        analysis_source = str(proxy_path)
                        logger.info("4k_proxy_created", path=proxy_path)

            # Calculate interval to ensure ≥95% coverage
            if interval_seconds is None:
                # interval = duration / (max_frames - 1) ensures last_frame >= duration * 0.95
                if max_frames > 1:
                    interval_seconds = video_duration / (max_frames - 1)
                else:
                    interval_seconds = video_duration / 2

            output_path = Path(output_dir)
            frame_samples = []
            intervals_in_duration = math.floor(video_duration / interval_seconds + 1e-9)
            sample_count = min(max(int(max_frames), 0), intervals_in_duration + 1)
            for index in range(sample_count):
                # Seeking exactly to the container duration is an end-of-file
                # request. Some recordings accept it, while others return
                # success without creating a frame. Keep the final sample
                # inside the media and verify the artifact before publishing
                # it to downstream analysis.
                safe_end = max(video_duration - 0.05, 0.0)
                requested_timestamp = min(index * interval_seconds, safe_end)
                frame = output_path / f"frame_{index + 1:04d}.jpg"
                # Input-side seeking lets FFmpeg jump to a nearby keyframe and
                # decode only the short GOP around each requested sample. This
                # avoids decoding hours of 60 fps footage to emit sparse frames.
                # A single sample can still fail near a damaged GOP or right at
                # the tail of a long recording (container footer, truncated
                # last group of pictures). One missing sample out of up to 100
                # must never abort the whole analysis, so back off and retry a
                # couple of nearby offsets before skipping this sample only.
                extracted = False
                for backoff in (0.0, 0.5, 2.0):
                    timestamp_seconds = max(requested_timestamp - backoff, 0.0)
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-ss",
                        f"{timestamp_seconds:.6f}",
                        "-i",
                        analysis_source,
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=320:-1",
                        str(frame),
                    ]
                    result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
                    if result.returncode == 0 and frame.is_file() and frame.stat().st_size > 0:
                        frame_samples.append(
                            FrameSample(
                                path=str(frame),
                                timestamp_seconds=timestamp_seconds,
                                source_width=getattr(probe_result, "width", None),
                                source_height=getattr(probe_result, "height", None),
                            )
                        )
                        extracted = True
                        break
                    logger.warning(
                        "ffmpeg_sample_retry",
                        timestamp_seconds=timestamp_seconds,
                        returncode=result.returncode,
                        error=result.stderr[-400:]
                        if result.returncode != 0
                        else "no_frame_written",
                    )
                if not extracted:
                    logger.error(
                        "ffmpeg_sample_skipped",
                        requested_timestamp_seconds=requested_timestamp,
                    )

            if not frame_samples:
                raise FFMpegError(
                    f"FFmpeg produced no usable frame across {sample_count} requested samples"
                )
            logger.info("frames_extracted", count=len(frame_samples), output_dir=output_dir)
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
                timeout=3600,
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
