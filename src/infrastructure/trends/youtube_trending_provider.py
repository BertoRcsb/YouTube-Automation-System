"""YouTube Trending Provider for market research evidence collection."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus
from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


class YouTubeTrendingProvider:
    """Collects trending video evidence using YouTube Data API videos.list with chart=mostPopular."""

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect trending video evidence for market research.

        Returns the currently trending videos in the gaming category (category 20)
        to provide market context for optimization decisions.
        """
        try:
            request = self.client.service.videos().list(
                part="snippet,statistics",
                chart="mostPopular",
                regionCode="BR",
                videoCategoryId="20",  # Gaming category
                maxResults=10,
            )
            response = request.execute()

            items = response.get("items", [])
            if not items:
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_TRENDING,
                    status=EvidenceStatus.EMPTY,
                    video_id=video_id,
                    payload={},
                    confidence=0.0,
                )

            payload = {
                "region": "BR",
                "category": "Gaming",
                "items": [
                    {
                        "video_id": item.get("id"),
                        "title": item.get("snippet", {}).get("title"),
                        "channel": item.get("snippet", {}).get("channelTitle"),
                        "views": int(item.get("statistics", {}).get("viewCount", 0) or 0),
                        "likes": int(item.get("statistics", {}).get("likeCount", 0) or 0),
                        "published_at": item.get("snippet", {}).get("publishedAt"),
                    }
                    for item in items
                ],
            }

            return EvidenceRecord(
                source=EvidenceSource.YOUTUBE_TRENDING,
                status=EvidenceStatus.AVAILABLE,
                video_id=video_id,
                payload=payload,
                confidence=0.85,
                provider="YouTubeTrendingProvider",
            )
        except Exception as exc:
            logger.warning(
                "youtube_trending_provider_error",
                error=str(exc)[:200],
                video_id=video_id,
            )
            return EvidenceRecord(
                source=EvidenceSource.YOUTUBE_TRENDING,
                status=EvidenceStatus.ERROR,
                video_id=video_id,
                error_code=type(exc).__name__,
                reason=str(exc)[:200],
                provider="YouTubeTrendingProvider",
            )


class TrendingProvider:
    """Raw trending provider protocol implementation for market research."""

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def trending(self, *, region: str | None = None, topic: str | None = None) -> list[dict]:
        """Get trending videos in a region and optional topic.

        Args:
            region: Optional region code (e.g., 'BR', 'US')
            topic: Optional topic filter (not used with YouTube API)

        Returns:
            List of trending videos
        """
        try:
            request = self.client.service.videos().list(
                part="snippet,statistics",
                chart="mostPopular",
                regionCode=region or "BR",
                videoCategoryId="20",  # Gaming category
                maxResults=10,
            )
            response = request.execute()

            return [
                {
                    "video_id": item.get("id"),
                    "title": item.get("snippet", {}).get("title"),
                    "channel": item.get("snippet", {}).get("channelTitle"),
                    "views": int(item.get("statistics", {}).get("viewCount", 0) or 0),
                    "likes": int(item.get("statistics", {}).get("likeCount", 0) or 0),
                    "published_at": item.get("snippet", {}).get("publishedAt"),
                }
                for item in response.get("items", [])
            ]
        except Exception as exc:
            logger.warning("trending_provider_error", error=str(exc)[:200], region=region)
            return []
