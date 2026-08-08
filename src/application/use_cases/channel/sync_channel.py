from uuid import UUID

import structlog

from src.domain.entities.channel import Channel
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.repositories.channel_repository_impl import (
    ChannelRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)
from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


class SyncChannelUseCase:
    """Synchronize YouTube channel videos."""

    def __init__(
        self,
        youtube_client: YouTubeClient,
        channel_repo: ChannelRepositoryImpl,
        video_repo: VideoRepositoryImpl,
    ):
        self.youtube_client = youtube_client
        self.channel_repo = channel_repo
        self.video_repo = video_repo

    async def execute(self) -> dict:
        """
        Sync channel videos.

        Returns:
            Sync result with counts
        """
        logger.info("sync_start", message="Starting channel sync")

        # Get authenticated channel
        channel_info = await self.youtube_client.get_authenticated_channel()
        logger.info("channel_found", channel_id=channel_info["youtube_channel_id"])

        # Check if channel already exists
        existing_channel = await self.channel_repo.find_by_youtube_id(
            channel_info["youtube_channel_id"]
        )

        if existing_channel:
            channel = existing_channel
            logger.info("channel_exists", channel_id=channel.id)
        else:
            channel = Channel(
                youtube_channel_id=channel_info["youtube_channel_id"],
                name=channel_info["name"],
                description=channel_info.get("description"),
            )
            await self.channel_repo.save(channel)
            logger.info("channel_created", channel_id=channel.id)

        # Get videos
        videos_data = await self.youtube_client.list_videos(
            channel_info["youtube_channel_id"]
        )
        logger.info("videos_found", count=len(videos_data))

        synced = 0
        skipped = 0
        failed = 0

        for video_data in videos_data:
            try:
                # Check if video already exists
                existing = await self.video_repo.find_by_youtube_id(
                    video_data["youtube_video_id"]
                )

                if existing:
                    skipped += 1
                    logger.info(
                        "video_skipped",
                        youtube_id=video_data["youtube_video_id"],
                        reason="already_synced",
                    )
                    continue

                # Get video duration
                try:
                    duration = await self.youtube_client.get_video_duration(
                        video_data["youtube_video_id"]
                    )
                except Exception as e:
                    logger.warning(
                        "duration_fetch_failed",
                        youtube_id=video_data["youtube_video_id"],
                        error=str(e),
                    )
                    duration = None

                # Create video
                video = Video(
                    channel_id=channel.id,
                    youtube_video_id=video_data["youtube_video_id"],
                    title=Title(video_data["title"]),
                    description=video_data.get("description"),
                    duration_seconds=duration,
                    source="youtube",
                )

                await self.video_repo.save(video)
                synced += 1
                logger.info(
                    "video_synced",
                    youtube_id=video.youtube_video_id,
                    video_id=str(video.id),
                )

            except Exception as e:
                failed += 1
                logger.error(
                    "video_sync_failed",
                    youtube_id=video_data["youtube_video_id"],
                    error=str(e),
                )

        logger.info(
            "sync_complete",
            synced=synced,
            skipped=skipped,
            failed=failed,
            channel_id=str(channel.id),
        )

        return {
            "channel_id": str(channel.id),
            "synced": synced,
            "skipped": skipped,
            "failed": failed,
            "total": len(videos_data),
        }
