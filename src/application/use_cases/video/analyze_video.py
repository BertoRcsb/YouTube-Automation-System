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
from src.domain.enums.video_asset_type import VideoAssetType
from src.domain.services.video_analysis_service import VideoAnalysisService
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import VideoRepositoryImpl
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor
from src.infrastructure.video.ffprobe import FFProbeError, FFProbeWrapper
from src.infrastructure.video.local_asset_resolver import (
    LocalVideoAssetResolver,
    ResolvedLocalVideoAsset,
)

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
        video_asset_repo=None,
        storage_path: str = "./storage",
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo
        self.ai_provider = ai_provider
        self.video_understanding_provider = video_understanding_provider
        self.video_asset_repo = video_asset_repo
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
            local_asset = await self._resolve_local_fallback(video)
            if local_asset is not None:
                return await self._analyze_local_video(video, local_asset=local_asset)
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

    async def _analyze_local_video(
        self,
        video: Video,
        *,
        local_asset: ResolvedLocalVideoAsset | None = None,
    ) -> dict:
        from src.application.services.local_content_analysis import run_local_content_analysis

        video_file = local_asset.path if local_asset is not None else self._get_local_video_file(video)
        if not video_file.exists():
            raise DeterministicAnalysisError(f"Video file not found: {video_file}")

        metadata = {
            "title": video.title.value,
            "description": video.description or "",
            "game": video.game or "",
            "source": video.source,
            "youtube_video_id": video.youtube_video_id,
        }

        # Run complete local analysis: ffmpeg extraction + Whisper transcription + Claude vision
        analysis_result = await run_local_content_analysis(
            video_path=str(video_file),
            storage_path=self.storage_path,
            video_id=str(video.id),
            metadata=metadata,
            ai_provider=self.ai_provider,
        )

        probe_result = analysis_result.probe_result
        analysis = analysis_result.ai_analysis
        frames = analysis_result.frame_paths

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
            "source_evidence": {
                "path": str(video_file),
                "sha256": local_asset.sha256 if local_asset else None,
                "match_source": local_asset.match_source if local_asset else "DECLARED_LOCAL_SOURCE",
                "duration_delta_seconds": local_asset.duration_delta_seconds if local_asset else None,
            },
        }

    async def _resolve_local_fallback(self, video: Video) -> ResolvedLocalVideoAsset | None:
        assets = []
        if self.video_asset_repo is not None:
            assets = await self.video_asset_repo.find_by_video_and_type(
                video.id.value,
                VideoAssetType.ORIGINAL,
            )
        return LocalVideoAssetResolver(self.storage_path).resolve(video, assets)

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
