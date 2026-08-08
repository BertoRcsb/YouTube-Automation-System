from uuid import UUID

import structlog

from src.domain.entities.analytics import Analytics
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class CollectAnalyticsUseCase:
    """Collect analytics for published videos."""

    def __init__(self, video_repo: VideoRepositoryImpl):
        self.video_repo = video_repo

    async def execute(
        self,
        video_id: UUID,
        views: int,
        likes: int,
        comments: int,
        shares: int,
        watch_time_hours: float,
        avg_view_duration_seconds: float,
        ctr: float,
    ) -> dict:
        """Collect and store analytics metrics."""
        logger.info("analytics_collection_start", video_id=str(video_id))

        try:
            # Get video
            video = await self.video_repo.find_by_id(video_id)
            if not video:
                raise ValueError(f"Video {video_id} not found")

            # Create analytics entity
            analytics = Analytics(
                video_id=video_id,
                views=views,
                likes=likes,
                comments=comments,
                shares=shares,
                watch_time_hours=watch_time_hours,
                avg_view_duration_seconds=avg_view_duration_seconds,
                ctr=ctr,
            )

            logger.info(
                "analytics_collected",
                video_id=str(video_id),
                views=views,
                engagement_rate=analytics.engagement_rate(),
            )

            return {
                "video_id": str(video_id),
                "views": analytics.views,
                "likes": analytics.likes,
                "comments": analytics.comments,
                "engagement_rate": analytics.engagement_rate(),
                "ctr": analytics.ctr,
                "watch_time_hours": analytics.watch_time_hours,
            }

        except Exception as e:
            logger.error("analytics_collection_failed", error=str(e))
            raise
