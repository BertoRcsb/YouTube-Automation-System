"""Channel History Provider for market research evidence collection."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus
from src.infrastructure.youtube.youtube_client import YouTubeApiError, YouTubeClient

logger = structlog.get_logger(__name__)


class ChannelHistoryProvider:
    """Collects channel history evidence from the authenticated user's channel.

    This provides internal context for optimization by showing what has
    worked historically on this channel.
    """

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect channel history evidence for the authenticated channel.

        Returns:
            EvidenceRecord with recent channel videos and their performance
        """
        try:
            # Get authenticated channel info
            channel = await self.client.get_authenticated_channel()
            if not channel.uploads_playlist_id:
                return EvidenceRecord(
                    source=EvidenceSource.CHANNEL_HISTORY,
                    status=EvidenceStatus.UNAVAILABLE,
                    video_id=video_id,
                    reason="Channel has no uploads playlist",
                    provider="ChannelHistoryProvider",
                )

            # List recent videos from the channel
            videos, _pages = await self.client.list_channel_videos(channel.uploads_playlist_id)
            if not videos:
                return EvidenceRecord(
                    source=EvidenceSource.CHANNEL_HISTORY,
                    status=EvidenceStatus.EMPTY,
                    video_id=video_id,
                    payload={
                        "provider": "ChannelHistoryProvider",
                        "fetched_at": datetime.now(UTC).isoformat(),
                    },
                    confidence=0.0,
                    provider="ChannelHistoryProvider",
                )

            # Get metadata enrichment for recent videos
            video_ids = [video.youtube_video_id for video in videos[:25]]
            enriched = await self.client.enrich_video_metadata(video_ids) if video_ids else {}

            payload = {
                "provider": "ChannelHistoryProvider",
                "fetched_at": datetime.now(UTC).isoformat(),
                "channel": channel.name,
                "channel_id": channel.youtube_channel_id,
                "subscriber_count": channel.subscriber_count,
                "total_videos": channel.video_count,
                "total_views": channel.view_count,
                "items": [
                    {
                        "video_id": video_data.youtube_video_id,
                        "title": video_data.title,
                        "views": video_data.view_count,
                        "likes": video_data.like_count,
                        "published_at": video_data.published_at,
                    }
                    for video_data in enriched.values()
                ],
            }

            return EvidenceRecord(
                source=EvidenceSource.CHANNEL_HISTORY,
                status=EvidenceStatus.AVAILABLE,
                video_id=video_id,
                payload=payload,
                confidence=0.9,
                provider="ChannelHistoryProvider",
            )
        except YouTubeApiError as exc:
            logger.info(
                "channel_history_provider_unavailable",
                error=str(exc)[:200],
                video_id=video_id,
            )
            return EvidenceRecord(
                source=EvidenceSource.CHANNEL_HISTORY,
                status=EvidenceStatus.UNAVAILABLE,
                video_id=video_id,
                reason=str(exc)[:200],
                provider="ChannelHistoryProvider",
            )
        except Exception as exc:
            logger.warning(
                "channel_history_provider_error",
                error=str(exc)[:200],
                video_id=video_id,
            )
            return EvidenceRecord(
                source=EvidenceSource.CHANNEL_HISTORY,
                status=EvidenceStatus.ERROR,
                video_id=video_id,
                error_code=type(exc).__name__,
                reason=str(exc)[:200],
                provider="ChannelHistoryProvider",
            )


class WebTrendProvider:
    """Raw web trend provider implementation for channel history context."""

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def trends(self, *, query: str, region: str | None = None) -> list[dict]:
        """Get channel history trends (uses authenticated channel context).

        Args:
            query: Not used for channel history (searches own channel)
            region: Not used for channel history

        Returns:
            List of recent channel videos with performance metrics
        """
        try:
            # Get authenticated channel info
            channel = await self.client.get_authenticated_channel()
            if not channel.uploads_playlist_id:
                return []

            # List recent videos from the channel
            videos, _pages = await self.client.list_channel_videos(channel.uploads_playlist_id)
            if not videos:
                return []

            # Get metadata enrichment for recent videos
            video_ids = [video.youtube_video_id for video in videos[:25]]
            enriched = await self.client.enrich_video_metadata(video_ids) if video_ids else {}

            return [
                {
                    "video_id": video_data.youtube_video_id,
                    "title": video_data.title,
                    "views": video_data.view_count,
                    "likes": video_data.like_count,
                    "duration_seconds": video_data.duration_seconds,
                    "published_at": video_data.published_at,
                }
                for video_data in enriched.values()
            ]
        except Exception as exc:
            logger.warning("web_trend_provider_error", error=str(exc)[:200], query=query)
            return []
