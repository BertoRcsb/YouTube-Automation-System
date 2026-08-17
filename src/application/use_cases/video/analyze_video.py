from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import structlog

from src.application.ports.ai_provider import AiProvider
from src.application.ports.video_understanding_provider import (
    DeterministicAnalysisError,
    ProviderCapabilityError,
    TransientProviderError,
    VideoSourceUnavailableError,
    VideoUnderstandingProvider,
)
from src.domain.entities.video import Video
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.infrastructure.persistence.repositories.analysis_repository_impl import AnalysisRepositoryImpl
from src.infrastructure.persistence.repositories.video_repository_impl import VideoRepositoryImpl
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor
from src.infrastructure.video.ffprobe import FFProbeError, FFProbeWrapper

logger = structlog.get_logger(__name__)


class VideoNotFoundError(Exception):
    pass


class AnalysisError(Exception):
    pass


@dataclass(frozen=True)
class AnalysisCapabilities:
    source: str
    video_understanding: str
    private_video_understanding: str
    local_file_required: bool


class AnalyzeVideoUseCase:
    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
        ai_provider: AiProvider,
        video_understanding_provider: VideoUnderstandingProvider | None = None,
        storage_path: str = "./storage",
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo
        self.ai_provider = ai_provider
        self.video_understanding_provider = video_understanding_provider
        self.storage_path = storage_path

    async def execute(self, video_id: UUID) -> dict:
        logger.info("analysis_start", video_id=str(video_id))
        video = await self.video_repo.find_by_id(video_id)
        if not video:
            raise VideoNotFoundError(f"Video {video_id} not found")

        try:
            video.mark_as_analyzing()
            await self.video_repo.save(video)

            source = (video.source or "").lower()
            if self._requires_local_file(source):
                return await self._analyze_local_video(video)
            return await self._analyze_youtube_video(video)
        except DeterministicAnalysisError as e:
            raise AnalysisError(str(e)) from e
        except (ProviderCapabilityError, VideoSourceUnavailableError):
            raise
        except FFProbeError as e:
            raise AnalysisError(f"Video probe failed: {e}") from e
        except TransientProviderError:
            raise
        except Exception as e:
            raise AnalysisError(f"Analysis failed: {e}") from e

    async def _analyze_local_video(self, video: Video) -> dict:
        video_file = self._get_local_video_file(video)
        if not video_file.exists():
            raise DeterministicAnalysisError(f"Video file not found: {video_file}")

        probe_result = FFProbeWrapper.probe_video(str(video_file))
        frames_dir = Path(self.storage_path) / "working" / str(video.id) / "frames"
        frames = FFMpegProcessor.extract_frames(
            str(video_file), str(frames_dir), interval_seconds=5.0, max_frames=100
        )
        audio_dir = Path(self.storage_path) / "working" / str(video.id)
        FFMpegProcessor.extract_audio(str(video_file), str(audio_dir / "audio.wav"))

        metadata = {
            "title": video.title.value,
            "description": video.description or "",
            "game": video.game or "",
            "video_duration_seconds": probe_result.duration_seconds,
            "resolution": f"{probe_result.width}x{probe_result.height}",
            "fps": probe_result.fps,
            "source": video.source,
            "youtube_video_id": video.youtube_video_id,
        }
        transcript = f"[Video: {video.title.value}]\n[Duration: {probe_result.duration_seconds:.0f}s]\n[Frames analyzed: {len(frames)}]"
        analysis = await self.ai_provider.analyze_video(
            transcript=transcript,
            metadata=metadata,
            frames_analysis={"frame_count": len(frames)},
        )
        edit_plan = VideoAnalysisService.create_edit_plan_from_analysis(
            video.id.value, analysis, probe_result.duration_seconds
        )
        await self.analysis_repo.save_edit_plan(edit_plan)
        video.mark_as_analyzed()
        await self.video_repo.save(video)
        cut_duration = VideoAnalysisService.get_cut_duration(edit_plan)
        keep_duration = VideoAnalysisService.get_keep_duration(edit_plan)
        total_duration = probe_result.duration_seconds
        compression_ratio = 1.0 - (cut_duration / total_duration) if total_duration > 0 else 1.0
        return {
            "video_id": str(video.id),
            "status": "success",
            "analysis_mode": "LOCAL_FILE",
            "local_file_required": True,
            "duration_seconds": total_duration,
            "engagement_score": analysis.engagement_score,
            "key_moments": len(analysis.key_moments),
            "pacing_issues": len(analysis.pacing_issues),
            "segments_generated": len(edit_plan.segments),
            "recommendations": analysis.recommendations,
            "cut_duration_seconds": cut_duration,
            "keep_duration_seconds": keep_duration,
            "compression_ratio": compression_ratio,
        }

    async def _analyze_youtube_video(self, video: Video) -> dict:
        if self.video_understanding_provider is None:
            return self._capability_result(
                video,
                capability="VIDIQ_RUNTIME_INTEGRATION_REQUIRED",
                private_capability="PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE"
                if video.source.lower() == "youtube_private"
                else "VIDIQ_RUNTIME_INTEGRATION_REQUIRED",
            )

        if video.source.lower() in {"youtube", "youtube_private", "youtube_live"} and video.youtube_video_id:
            private = video.source.lower() == "youtube_private"
            try:
                evidence = await self.video_understanding_provider.analyze_video(
                    video.youtube_video_id,
                    private=private,
                )
                transcript = await self.video_understanding_provider.get_transcript(
                    video.youtube_video_id,
                    private=private,
                )
            except ProviderCapabilityError as exc:
                return self._capability_result(
                    video,
                    capability=str(exc),
                    private_capability="PRIVATE_VIDEO_UNDERSTANDING_UNAVAILABLE"
                    if private
                    else str(exc),
                )
            video.mark_as_analyzed()
            await self.video_repo.save(video)
            return {
                "video_id": str(video.id),
                "youtube_video_id": video.youtube_video_id,
                "status": "success",
                "analysis_mode": "YOUTUBE_REMOTE",
                "local_file_required": False,
                "capability": evidence.get("capability", "AVAILABLE"),
                "privacy": "private" if private else "public",
                "transcript_available": transcript is not None,
                "evidence": evidence,
            }

        raise VideoSourceUnavailableError(f"Unsupported source: {video.source}")

    @staticmethod
    def _requires_local_file(source: str) -> bool:
        return source in {"local_file", "ps5_master", "local", "file"}

    def _get_local_video_file(self, video: Video) -> Path:
        return Path(self.storage_path) / "incoming" / f"{video.youtube_video_id}.mp4"

    def _capability_result(
        self,
        video: Video,
        *,
        capability: str,
        private_capability: str,
    ) -> dict:
        return {
            "video_id": str(video.id),
            "youtube_video_id": video.youtube_video_id,
            "status": "blocked",
            "analysis_mode": "YOUTUBE_REMOTE",
            "local_file_required": False,
            "capability": capability,
            "private_video_capability": private_capability,
            "privacy": "private" if video.source.lower() == "youtube_private" else "public",
            "evidence": {
                "capability": capability,
                "sources": {
                    "VIDEO_METADATA": "AVAILABLE",
                    "VIDEO_WATCH": "UNAVAILABLE",
                    "VIDEO_TRANSCRIPT": "UNAVAILABLE",
                    "YOUTUBE_ANALYTICS": "AVAILABLE_EMPTY",
                    "VIDIQ_KEYWORD": "UNAVAILABLE",
                    "VIDIQ_TREND": "UNAVAILABLE",
                    "VIDIQ_OUTLIER": "UNAVAILABLE",
                    "VIDIQ_SIMILAR": "UNAVAILABLE",
                    "COMPETITOR_WATCH": "UNAVAILABLE",
                },
            },
        }
