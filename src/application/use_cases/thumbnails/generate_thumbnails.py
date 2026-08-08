from uuid import UUID

import structlog

from src.infrastructure.ai.thumbnail_provider import ThumbnailProvider
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class GenerateThumbnailsUseCase:
    """Generate thumbnail candidates for a video."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo

    async def execute(self, video_id: UUID, frames: list[str], analysis: dict) -> dict:
        """Generate thumbnail candidates."""
        logger.info("thumbnail_generation_start", video_id=str(video_id))

        try:
            provider = ThumbnailProvider()

            candidates = await provider.generate_candidates(frames, analysis)

            best = await provider.select_best(candidates)

            logger.info(
                "thumbnails_generated",
                candidates=len(candidates),
                best_score=best.score,
            )

            return {
                "video_id": str(video_id),
                "candidates": [
                    {
                        "frame_path": c.frame_path,
                        "timestamp": c.timestamp_seconds,
                        "score": c.score,
                        "reason": c.reason,
                    }
                    for c in candidates
                ],
                "best": {
                    "frame_path": best.frame_path,
                    "score": best.score,
                    "reason": best.reason,
                },
            }

        except Exception as e:
            logger.error("thumbnail_generation_failed", error=str(e))
            raise
