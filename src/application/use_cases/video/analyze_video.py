import os
from pathlib import Path
from uuid import UUID

import structlog

from src.application.ports.ai_provider import AiProvider
from src.domain.entities.video import Video
from src.domain.enums.video_status import VideoStatus
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor
from src.infrastructure.video.ffprobe import FFProbeWrapper, FFProbeError

logger = structlog.get_logger(__name__)


class VideoNotFoundError(Exception):
    """Raised when video cannot be found."""

    pass


class AnalysisError(Exception):
    """Raised when analysis fails."""

    pass


class AnalyzeVideoUseCase:
    """Analyze a video and generate edit plan."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
        ai_provider: AiProvider,
        storage_path: str = "./storage",
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo
        self.ai_provider = ai_provider
        self.storage_path = storage_path

    async def execute(self, video_id: UUID) -> dict:
        """
        Analyze a video and generate edit plan.

        Steps:
        1. Find video in database
        2. Download video file if needed
        3. Extract frames and audio
        4. Run AI analysis
        5. Generate edit plan from analysis
        6. Persist results

        Args:
            video_id: Video ID to analyze

        Returns:
            Analysis result with metrics
        """
        logger.info("analysis_start", video_id=str(video_id))

        # Find video
        video = await self.video_repo.find_by_id(video_id)
        if not video:
            logger.error("video_not_found", video_id=str(video_id))
            raise VideoNotFoundError(f"Video {video_id} not found")

        try:
            # Mark video as analyzing
            video.mark_as_analyzing()
            await self.video_repo.save(video)

            # Get video file path
            video_file = self._get_video_file(video)

            if not os.path.exists(video_file):
                logger.error("video_file_not_found", path=video_file)
                raise AnalysisError(f"Video file not found: {video_file}")

            logger.info("video_file_found", path=video_file)

            # Probe video for metadata
            probe_result = FFProbeWrapper.probe_video(video_file)
            logger.info(
                "video_probed",
                duration=probe_result.duration_seconds,
                resolution=f"{probe_result.width}x{probe_result.height}",
                fps=probe_result.fps,
            )

            # Extract frames (sample every 5 seconds)
            frames_dir = Path(self.storage_path) / "working" / str(video.id) / "frames"
            frames = FFMpegProcessor.extract_frames(
                video_file,
                str(frames_dir),
                interval_seconds=5.0,
                max_frames=100,
            )
            logger.info("frames_extracted", count=len(frames))

            # Extract audio for transcription (future phase)
            audio_dir = Path(self.storage_path) / "working" / str(video.id)
            audio_file = FFMpegProcessor.extract_audio(
                video_file,
                str(audio_dir / "audio.wav"),
            )
            logger.info("audio_extracted", path=audio_file)

            # Prepare metadata for AI
            metadata = {
                "title": video.title.value,
                "description": video.description or "",
                "game": video.game or "",
                "duration_seconds": probe_result.duration_seconds,
                "resolution": f"{probe_result.width}x{probe_result.height}",
                "fps": probe_result.fps,
            }

            # For now, use empty transcript (future: speech-to-text)
            transcript = f"[Video: {video.title.value}]\n[Duration: {probe_result.duration_seconds:.0f}s]\n[Frames analyzed: {len(frames)}]"

            # Run AI analysis
            logger.info("ai_analysis_start")
            analysis = await self.ai_provider.analyze_video(
                transcript=transcript,
                metadata=metadata,
                frames_analysis={"frame_count": len(frames)},
            )
            logger.info(
                "ai_analysis_complete",
                engagement_score=analysis.engagement_score,
                key_moments=len(analysis.key_moments),
                pacing_issues=len(analysis.pacing_issues),
            )

            # Generate edit plan from analysis
            edit_plan = VideoAnalysisService.create_edit_plan_from_analysis(
                video.id.value,
                analysis,
                probe_result.duration_seconds,
            )

            cut_duration = VideoAnalysisService.get_cut_duration(edit_plan)
            keep_duration = VideoAnalysisService.get_keep_duration(edit_plan)
            compression_ratio = 1.0 - (
                cut_duration / probe_result.duration_seconds
            ) if probe_result.duration_seconds > 0 else 0.0

            logger.info(
                "edit_plan_created",
                segments=len(edit_plan.segments),
                keep_duration=keep_duration,
                cut_duration=cut_duration,
                compression_ratio=compression_ratio,
            )

            # Persist edit plan
            await self.analysis_repo.save_edit_plan(edit_plan)

            # Mark video as analyzed
            video.mark_as_analyzed()
            await self.video_repo.save(video)

            logger.info("analysis_complete", video_id=str(video.id))

            return {
                "video_id": str(video.id),
                "status": "success",
                "duration_seconds": probe_result.duration_seconds,
                "engagement_score": analysis.engagement_score,
                "key_moments": len(analysis.key_moments),
                "pacing_issues": len(analysis.pacing_issues),
                "segments_generated": len(edit_plan.segments),
                "keep_duration_seconds": keep_duration,
                "cut_duration_seconds": cut_duration,
                "compression_ratio": compression_ratio,
                "recommendations": analysis.recommendations,
            }

        except FFProbeError as e:
            logger.error("ffprobe_error", error=str(e))
            raise AnalysisError(f"Video probe failed: {e}")
        except Exception as e:
            logger.error("analysis_failed", error=str(e))
            raise AnalysisError(f"Analysis failed: {e}")

    def _get_video_file(self, video: Video) -> str:
        """Get local path to video file."""
        # For now, assume videos are stored in working directory
        # In real scenario, would download from YouTube or GCS
        video_file = Path(self.storage_path) / "incoming" / f"{video.youtube_video_id}.mp4"

        if not video_file.exists():
            # Try other common locations
            for ext in [".mkv", ".avi", ".mov"]:
                alt_file = Path(self.storage_path) / "incoming" / f"{video.youtube_video_id}{ext}"
                if alt_file.exists():
                    return str(alt_file)

        return str(video_file)
