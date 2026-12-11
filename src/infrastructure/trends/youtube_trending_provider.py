"""YouTube Trending Provider for market research evidence collection."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus
from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


class YouTubeTrendingProvider:
    """Collects trending video evidence using YouTube Data API videos.list with chart=mostPopular."""

    DEFAULT_REGION = "BR"
    DEFAULT_CATEGORY_ID = "20"  # Gaming category
    CATEGORY_LABELS = {"20": "Gaming"}

    def __init__(
        self,
        youtube_client: YouTubeClient,
        region: str | None = None,
        category_id: str | None = None,
    ):
        """Create the provider.

        Args:
            youtube_client: Authenticated YouTube API client.
            region: Region code for the market being researched (from config).
                Falls back to DEFAULT_REGION when not supplied.
            category_id: YouTube video category to pull trending videos from,
                derived from the content being optimized. Falls back to the
                gaming category when not supplied.
        """
        self.client = youtube_client
        self.region = region or self.DEFAULT_REGION
        self.category_id = category_id or self.DEFAULT_CATEGORY_ID

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect trending video evidence for market research.

        Returns the currently trending videos in the configured region and
        category to provide market context for optimization decisions.
        """
        try:
            request = self.client.service.videos().list(
                part="snippet,statistics",
                chart="mostPopular",
                regionCode=self.region,
                videoCategoryId=self.category_id,
                maxResults=10,
            )
            response = request.execute()

            items = response.get("items", [])
            if not items:
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_TRENDING,
                    status=EvidenceStatus.EMPTY,
                    video_id=video_id,
                    payload={
                        "provider": "YouTubeTrendingProvider",
                        "fetched_at": datetime.now(UTC).isoformat(),
                        "region": self.region,
                        "category": self.CATEGORY_LABELS.get(self.category_id, self.category_id),
                    },
                    confidence=0.0,
                )

            payload = {
                "provider": "YouTubeTrendingProvider",
                "fetched_at": datetime.now(UTC).isoformat(),
                "region": self.region,
                "category": self.CATEGORY_LABELS.get(self.category_id, self.category_id),
                "items": [
                    {
                        "video_id": item.get("id"),
                        "title": item.get("snippet", {}).get("title"),
                        "channel": item.get("snippet", {}).get("channelTitle"),
                        "views": (
                            int(item["statistics"]["viewCount"])
                            if item.get("statistics", {}).get("viewCount") is not None
                            else None
                        ),
                        "likes": (
                            int(item["statistics"]["likeCount"])
                            if item.get("statistics", {}).get("likeCount") is not None
                            else None
                        ),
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
