from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import structlog

from src.application.ports.youtube_gateway import YouTubeGatewayPort
from src.domain.entities.channel import Channel
from src.domain.entities.video import Video
from src.domain.repositories.channel_repository import ChannelRepository
from src.domain.repositories.video_repository import VideoRepository
from src.domain.value_objects.sync_result import SyncResult
from src.domain.value_objects.title import Title

logger = structlog.get_logger(__name__)


class SyncYouTubeChannelError(Exception):
    """Base error for channel sync."""


class OAuthNotConfiguredError(SyncYouTubeChannelError):
    """Raised when OAuth is not configured."""


class OAuthExpiredError(SyncYouTubeChannelError):
    """Raised when OAuth credentials are expired or invalid."""


class YouTubeApiSyncError(SyncYouTubeChannelError):
    """Raised when YouTube API fails during sync."""


class QuotaExceededError(YouTubeApiSyncError):
    """Raised when YouTube API quota is exceeded."""


class ChannelNotFoundError(SyncYouTubeChannelError):
    """Raised when the authenticated channel cannot be resolved."""


class DatabaseSyncError(SyncYouTubeChannelError):
    """Raised when persistence fails."""


@dataclass
class SyncStats:
    videos_found: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    failed: int = 0
    pages_fetched: int = 0


class SyncChannelUseCase:
    """Synchronize the authenticated YouTube channel into PostgreSQL."""

    def __init__(
        self,
        youtube_gateway: YouTubeGatewayPort,
        channel_repo: ChannelRepository,
        video_repo: VideoRepository,
    ):
        self.youtube_gateway = youtube_gateway
        self.channel_repo = channel_repo
        self.video_repo = video_repo

    async def execute(self) -> SyncResult:
        started_at = datetime.now(UTC).replace(tzinfo=None)
        logger.info("youtube_sync_started")

        try:
            channel_data = await self.youtube_gateway.get_authenticated_channel()
            if not channel_data.uploads_playlist_id:
                raise ChannelNotFoundError("Authenticated channel does not expose uploads playlist")

            logger.info(
                "youtube_channel_resolved",
                channel_id=channel_data.youtube_channel_id,
                channel_title=channel_data.name,
            )

            channel = await self._upsert_channel(channel_data)
            playlist_videos, pages_fetched = await self.youtube_gateway.list_channel_videos(
                channel_data.uploads_playlist_id
            )
            playlist_videos = self._deduplicate_videos(playlist_videos)
            video_ids = [video.youtube_video_id for video in playlist_videos]
            metadata = await self.youtube_gateway.enrich_video_metadata(video_ids)
            existing = {
                video.youtube_video_id: video
                for video in await self.video_repo.find_by_channel(channel.id)
            }

            stats = SyncStats(videos_found=len(video_ids), pages_fetched=pages_fetched)
            upsert_videos: list[Video] = []

            for basic_video in playlist_videos:
                enriched = metadata.get(basic_video.youtube_video_id)
                merged = self._merge_video_data(channel.id, basic_video, enriched)
                current = existing.get(merged.youtube_video_id)
                if current is None:
                    stats.created += 1
                    upsert_videos.append(merged)
                    continue
                if self._video_changed(current, merged):
                    stats.updated += 1
                    upsert_videos.append(merged)
                else:
                    stats.unchanged += 1

            try:
                await self.video_repo.bulk_upsert(upsert_videos)
            except AttributeError:
                for video in upsert_videos:
                    await self.video_repo.save(video)
            except Exception as exc:
                raise DatabaseSyncError(str(exc)) from exc

            finished_at = datetime.now(UTC).replace(tzinfo=None)
            result = SyncResult(
                channel_id=channel.id,
                channel_title=channel.name,
                videos_found=stats.videos_found,
                created=stats.created,
                updated=stats.updated,
                unchanged=stats.unchanged,
                failed=stats.failed,
                pages_fetched=stats.pages_fetched,
                started_at=started_at,
                finished_at=finished_at,
            )
            logger.info("youtube_sync_completed", result=result.to_dict())
            return result
        except SyncYouTubeChannelError:
            logger.exception("youtube_sync_failed")
            raise
        except Exception as exc:
            logger.exception("youtube_sync_failed", error=str(exc))
            raise YouTubeApiSyncError(str(exc)) from exc

    async def _upsert_channel(self, channel_data) -> Channel:
        existing = await self.channel_repo.find_by_youtube_id(channel_data.youtube_channel_id)
        if existing:
            if (
                existing.name != channel_data.name
                or existing.description != channel_data.description
            ):
                existing.update_name(channel_data.name)
                existing.update_description(channel_data.description)
                await self.channel_repo.save(existing)
            return existing

        channel = Channel(
            youtube_channel_id=channel_data.youtube_channel_id,
            name=channel_data.name,
            description=channel_data.description,
        )
        try:
            await self.channel_repo.save(channel)
        except Exception as exc:
            raise DatabaseSyncError(str(exc)) from exc
        return channel

    @staticmethod
    def _deduplicate_videos(videos):
        seen = set()
        unique = []
        duplicates = 0
        for video in videos:
            if video.youtube_video_id in seen:
                duplicates += 1
                continue
            seen.add(video.youtube_video_id)
            unique.append(video)
        if duplicates:
            logger.info("youtube_playlist_duplicates_skipped", duplicates=duplicates)
        return unique

    def _merge_video_data(self, channel_id: UUID, basic_video, enriched_video) -> Video:
        title = (
            enriched_video.title if enriched_video and enriched_video.title else basic_video.title
        )
        if not title:
            title = f"Video {basic_video.youtube_video_id}"
        description = (
            enriched_video.description
            if enriched_video and enriched_video.description is not None
            else basic_video.description
        )
        duration_seconds = enriched_video.duration_seconds if enriched_video else None
        privacy_status = getattr(enriched_video, "privacy_status", None) if enriched_video else None
        source = "youtube_private" if (privacy_status or "").lower() == "private" else "youtube"

        return Video(
            channel_id=channel_id,
            youtube_video_id=basic_video.youtube_video_id,
            title=Title(title),
            description=description,
            duration_seconds=duration_seconds,
            source=source,
        )

    @staticmethod
    def _video_changed(existing: Video, candidate: Video) -> bool:
        return (
            existing.channel_id != candidate.channel_id
            or existing.title.value != candidate.title.value
            or existing.description != candidate.description
            or existing.duration_seconds != candidate.duration_seconds
            or existing.source != candidate.source
            or existing.game != candidate.game
        )
