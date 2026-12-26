from uuid import UUID

import structlog

from src.application.ports.seo_provider import SeoProvider
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class VideoNotFoundError(Exception):
    """Raised when video cannot be found."""

    pass


class SeoGenerationError(Exception):
    """Raised when SEO generation fails."""

    pass


class GenerateSeoUseCase:
    """Generate SEO metadata for a video."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
        seo_provider: SeoProvider,
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo
        self.seo_provider = seo_provider

    async def execute(self, video_id: UUID) -> dict:
        """
        Generate SEO metadata for a video.

        Steps:
        1. Find video
        2. Get analysis results (if exists)
        3. Generate SEO with provider
        4. Create SeoAnalysis entity
        5. Persist to database

        Args:
            video_id: Video ID to generate SEO for

        Returns:
            SEO generation result
        """
        logger.info("seo_generation_start", video_id=str(video_id))

        # Find video
        video = await self.video_repo.find_by_id(video_id)
        if not video:
            logger.error("video_not_found", video_id=str(video_id))
            raise VideoNotFoundError(f"Video {video_id} not found")

        try:
            # Get analysis if exists
            analysis = await self.analysis_repo.find_edit_plan_by_video(video_id)

            # Prepare metadata
            metadata = {
                "title": video.title.value,
                "description": video.description or "",
                "game": video.game or "",
                "video_duration_seconds": video.duration_seconds or 0,
                "source": video.source,
                "youtube_video_id": video.youtube_video_id,
            }

            # Create transcript placeholder (future: speech-to-text)
            transcript = (
                f"[{video.title.value}] This is a gaming video about {video.game or 'gameplay'}"
            )

            # Prepare analysis data
            analysis_data = None
            if analysis:
                analysis_data = {
                    "segments": len(analysis.segments),
                    "keep_duration": analysis.total_keep_duration().seconds,
                    "cut_duration": analysis.total_cut_duration().seconds,
                }

            logger.info("seo_provider_call")
            # Generate SEO with provider
            seo_result = await self.seo_provider.generate_seo(
                title=video.title.value,
                transcript=transcript,
                metadata=metadata,
                analysis=analysis_data,
            )

            logger.info(
                "seo_generated",
                seo_score=seo_result.seo_score,
                keywords=len(seo_result.keywords),
                tags=len(seo_result.tags),
            )

            # Create SeoAnalysis entity
            best_title = (
                seo_result.title_candidates[0] if seo_result.title_candidates else video.title.value
            )

            seo_analysis = SeoAnalysis(
                video_id=video_id,
                title=Title(best_title),
                description=seo_result.description,
                tags=Tags(seo_result.tags),
                keywords=seo_result.keywords,
                hashtags=seo_result.hashtags,
                seo_score=SeoScore(seo_result.seo_score)
                if seo_result.seo_score is not None
                else None,
                recommendations=seo_result.recommendations,
            )

            # Persist
            await self.analysis_repo.save_seo_analysis(seo_analysis)

            logger.info("seo_persisted", video_id=str(video_id))

            return {
                "video_id": str(video_id),
                "status": "success",
                "title": best_title,
                "description_length": len(seo_result.description),
                "tags_count": len(seo_result.tags),
                "hashtags_count": len(seo_result.hashtags),
                "keywords": seo_result.keywords,
                "seo_score": seo_result.seo_score,
                "search_intent": seo_result.search_intent,
                "recommendations": seo_result.recommendations,
                "title_candidates": seo_result.title_candidates,
            }

        except Exception as e:
            logger.error("seo_generation_failed", error=str(e))
            raise SeoGenerationError(f"SEO generation failed: {e}") from e
