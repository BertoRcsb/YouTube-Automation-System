from uuid import UUID

import structlog

from src.domain.enums.publication_status import PublicationStatus
from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class PublishVideoUseCase:
    """Publish a video to YouTube."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        publication_repo: PublicationRepositoryImpl,
    ):
        self.video_repo = video_repo
        self.publication_repo = publication_repo

    async def execute(self, video_id: UUID) -> dict:
        """Publish video to YouTube."""
        logger.info("publication_start", video_id=str(video_id))

        publication = None
        try:
            # Get video
            video = await self.video_repo.find_by_id(video_id)
            if not video:
                raise ValueError(f"Video {video_id} not found")

            # Get publication
            publication = await self.publication_repo.find_by_video(video_id)
            if not publication:
                raise ValueError(f"Publication for {video_id} not found")

            # Check if approved — BLOCKING GATE
            if publication.status != PublicationStatus.APPROVED:
                raise ValueError(
                    f"Video not approved. Status: {publication.status.value}"
                )

            # Start publishing
            publication.start_publishing()
            await self.publication_repo.save(publication)

            logger.info("publishing_started", video_id=str(video_id))

            # Simulate YouTube upload (real implementation would use YouTube API)
            # In production: call YouTubeClient.upload_video()

            # Mark as published
            publication.mark_published()
            await self.publication_repo.save(publication)

            logger.info("video_published", video_id=str(video_id))

            return {
                "video_id": str(video_id),
                "status": "published",
                "youtube_video_id": video.youtube_video_id,
            }

        except Exception as e:
            logger.error("publication_failed", error=str(e))
            if publication is not None:
                publication.mark_failed()
                await self.publication_repo.save(publication)
            raise
