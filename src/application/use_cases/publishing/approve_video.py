from uuid import UUID

import structlog

from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class ApproveVideoUseCase:
    """Approve a video for publication."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        publication_repo: PublicationRepositoryImpl,
    ):
        self.video_repo = video_repo
        self.publication_repo = publication_repo

    async def execute(self, video_id: UUID) -> dict:
        """Approve video for publication."""
        logger.info("approval_start", video_id=str(video_id))

        try:
            # Get video
            video = await self.video_repo.find_by_id(video_id)
            if not video:
                raise ValueError(f"Video {video_id} not found")

            # Get publication
            publication = await self.publication_repo.find_by_video(video_id)
            if not publication:
                raise ValueError(f"Publication for {video_id} not found")

            # Approve
            publication.approve()
            await self.publication_repo.save(publication)

            logger.info("video_approved", video_id=str(video_id))

            return {
                "video_id": str(video_id),
                "status": publication.status.value,
                "can_publish": publication.can_publish(),
            }

        except Exception as e:
            logger.error("approval_failed", error=str(e))
            raise
