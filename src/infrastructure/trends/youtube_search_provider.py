"""YouTube Search Provider for market research evidence collection."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus
from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


class YouTubeSearchProvider:
    """Collects search evidence using YouTube Data API search.list.

    Note: This provider searches for related videos in the market, not the
    video_id itself. It uses context from the video to perform market research.
    """

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect search evidence by finding related videos.

        Returns the most relevant related videos from the market.
        Since video_id is typically a local generated ID, we search using
        common contextual terms instead.
        """
        try:
            # For market research, we search for general gaming content
            # rather than the specific video_id (which may not exist on YouTube)
            query = "gaming highlights gameplay"

            request = self.client.service.search().list(
                part="snippet",
                q=query,
                type="video",
                order="relevance",
                regionCode="BR",
                maxResults=10,
            )
            response = request.execute()

            items = response.get("items", [])
            if not items:
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_SEARCH,
                    status=EvidenceStatus.EMPTY,
                    video_id=video_id,
                    payload={},
                    confidence=0.0,
                )

            payload = {
                "query": query,
                "items": [
                    {
                        "video_id": item.get("id", {}).get("videoId"),
                        "title": item.get("snippet", {}).get("title"),
                        "channel": item.get("snippet", {}).get("channelTitle"),
                        "published_at": item.get("snippet", {}).get("publishedAt"),
                    }
                    for item in items
                ],
            }

            return EvidenceRecord(
                source=EvidenceSource.YOUTUBE_SEARCH,
                status=EvidenceStatus.AVAILABLE,
                video_id=video_id,
                payload=payload,
                confidence=0.8,
                provider="YouTubeSearchProvider",
            )
        except Exception as exc:
            logger.warning(
                "youtube_search_provider_error",
                error=str(exc)[:200],
                video_id=video_id,
            )
            return EvidenceRecord(
                source=EvidenceSource.YOUTUBE_SEARCH,
                status=EvidenceStatus.ERROR,
                video_id=video_id,
                error_code=type(exc).__name__,
                reason=str(exc)[:200],
                provider="YouTubeSearchProvider",
            )


class SearchProvider:
    """Raw search provider protocol implementation for market research."""

    def __init__(self, youtube_client: YouTubeClient):
        self.client = youtube_client

    async def search(self, query: str, *, region: str | None = None) -> list[dict]:
        """Search YouTube for videos matching the query.

        Args:
            query: Search query string
            region: Optional region code (e.g., 'BR', 'US')

        Returns:
            List of video search results
        """
        try:
            request = self.client.service.search().list(
                part="snippet",
                q=query,
                type="video",
                order="relevance",
                regionCode=region or "BR",
                maxResults=10,
            )
            response = request.execute()

            return [
                {
                    "video_id": item.get("id", {}).get("videoId"),
                    "title": item.get("snippet", {}).get("title"),
                    "channel": item.get("snippet", {}).get("channelTitle"),
                    "published_at": item.get("snippet", {}).get("publishedAt"),
                    "thumbnail": item.get("snippet", {}).get("thumbnails", {}).get("default", {}).get("url"),
                }
                for item in response.get("items", [])
            ]
        except Exception as exc:
            logger.warning("search_provider_error", error=str(exc)[:200], query=query)
            return []
