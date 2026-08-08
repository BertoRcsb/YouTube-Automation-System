from uuid import UUID

import structlog

from src.domain.entities.edit_plan import SegmentType
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class IdentifyShortsUseCase:
    """Identify and extract shorts candidates from video."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo

    async def execute(self, video_id: UUID) -> dict:
        """Identify shorts candidates from edit plan."""
        logger.info("shorts_identification_start", video_id=str(video_id))

        try:
            # Get edit plan
            edit_plan = await self.analysis_repo.find_edit_plan_by_video(video_id)

            if not edit_plan:
                logger.warning("no_edit_plan_found", video_id=str(video_id))
                return {"shorts_candidates": []}

            # Find SHORT_CANDIDATE segments
            short_candidates = edit_plan.short_candidates()

            logger.info("shorts_identified", count=len(short_candidates))

            return {
                "video_id": str(video_id),
                "shorts_count": len(short_candidates),
                "candidates": [
                    {
                        "start_ms": s.start.milliseconds,
                        "end_ms": s.end.milliseconds,
                        "duration_ms": s.duration().milliseconds,
                        "reason": s.reason,
                    }
                    for s in short_candidates
                ],
            }

        except Exception as e:
            logger.error("shorts_identification_failed", error=str(e))
            raise
