"""YouTube Search Provider for market research evidence collection."""

from __future__ import annotations

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus
from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


class YouTubeSearchProvider:
    """Collects search evidence using YouTube Data API search.list.

    Note: This provider searches for related videos in the market, not the
    video_id itself. It uses context from the video to perform market research.
    """

    DEFAULT_QUERY = "gaming highlights gameplay"
    DEFAULT_REGION = "BR"

    def __init__(
        self,
        youtube_client: YouTubeClient,
        query: str | None = None,
        region: str | None = None,
    ):
        """Create the provider.

        Args:
            youtube_client: Authenticated YouTube API client.
            query: Content-derived search query (e.g. game/topic name pulled
                from the video's ContentIdentity). Falls back to a generic
                gaming query when not supplied so existing call sites keep
                working.
            region: Region code for the market being researched. Falls back
                to DEFAULT_REGION when not supplied.
        """
        self.client = youtube_client
        self.query = query or self.DEFAULT_QUERY
        self.region = region or self.DEFAULT_REGION

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect search evidence by finding related videos.

        Returns the most relevant related videos from the market, using the
        content-derived query/region configured on this provider instead of
        the specific video_id (which may not exist on YouTube).
        """
        try:
            query = self.query

            request = self.client.service.search().list(
                part="snippet",
                q=query,
                type="video",
                order="relevance",
                regionCode=self.region,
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
