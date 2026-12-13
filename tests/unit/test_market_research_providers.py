"""Unit tests for market research providers (WS04)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.domain.entities.evidence import EvidenceStatus
from src.infrastructure.trends.channel_history_provider import (
    ChannelHistoryProvider,
    WebTrendProvider,
)
from src.infrastructure.trends.youtube_search_provider import (
    SearchProvider,
    YouTubeSearchProvider,
)
from src.infrastructure.trends.youtube_trending_provider import (
    TrendingProvider,
    YouTubeTrendingProvider,
)


@pytest.mark.asyncio
class TestYouTubeSearchProvider:
    """Tests for YouTubeSearchProvider (FIX08 - WS04)."""

    async def test_collect_returns_evidence_record_with_available_status_on_success(self):
        """Should return AVAILABLE EvidenceRecord when search succeeds."""
        mock_client = MagicMock()
        mock_client.service.search.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": {"videoId": "vid1"},
                    "snippet": {
                        "title": "Gaming Highlights",
                        "channelTitle": "Channel1",
                        "publishedAt": "2026-01-01T00:00:00Z",
                    },
                }
            ]
        }

        provider = YouTubeSearchProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.AVAILABLE
        assert record.payload["items"]
        assert record.confidence == 0.8

    async def test_collect_searches_primary_and_international_region_with_provenance(self):
        mock_client = MagicMock()
        execute = mock_client.service.search.return_value.list.return_value.execute
        execute.side_effect = [
            {
                "items": [
                    {"id": {"videoId": "br1"}, "snippet": {"title": "Título BR"}}
                ]
            },
            {
                "items": [
                    {"id": {"videoId": "us1"}, "snippet": {"title": "US title"}}
                ]
            },
        ]

        record = await YouTubeSearchProvider(mock_client, query="Arma Reforger").collect(
            "target-video"
        )

        assert record.status == EvidenceStatus.AVAILABLE
        assert [(item["video_id"], item["region_code"]) for item in record.payload["items"]] == [
            ("br1", "BR"),
            ("us1", "US"),
        ]
        calls = mock_client.service.search.return_value.list.call_args_list
        assert [call.kwargs["regionCode"] for call in calls] == ["BR", "US"]
        assert [call.kwargs["relevanceLanguage"] for call in calls] == ["pt", "en"]

    async def test_international_search_failure_preserves_primary_results(self):
        mock_client = MagicMock()
        execute = mock_client.service.search.return_value.list.return_value.execute
        execute.side_effect = [
            {"items": [{"id": {"videoId": "br1"}, "snippet": {"title": "Título BR"}}]},
            RuntimeError("US search unavailable"),
        ]

        record = await YouTubeSearchProvider(mock_client).collect("target-video")

        assert record.status == EvidenceStatus.AVAILABLE
        assert [item["region_code"] for item in record.payload["items"]] == ["BR"]
        assert "US" in record.payload["international_errors"]

    async def test_collect_returns_empty_record_when_no_results(self):
        """Should return EMPTY EvidenceRecord when search returns no results."""
        mock_client = MagicMock()
        mock_client.service.search.return_value.list.return_value.execute.return_value = {
            "items": []
        }

        provider = YouTubeSearchProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.EMPTY
        assert record.confidence == 0.0

    async def test_collect_returns_error_record_on_exception(self):
        """Should return ERROR EvidenceRecord when API call raises exception."""
        mock_client = MagicMock()
        mock_client.service.search.return_value.list.return_value.execute.side_effect = (
            Exception("API Error")
        )

        provider = YouTubeSearchProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.ERROR
        assert record.error_code == "Exception"
        assert "API Error" in record.reason

    async def test_search_returns_list_of_dicts(self):
        """SearchProvider.search should return list of dict results."""
        mock_client = MagicMock()
        mock_client.service.search.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": {"videoId": "vid1"},
                    "snippet": {
                        "title": "Test Video",
                        "channelTitle": "Test Channel",
                        "publishedAt": "2026-01-01T00:00:00Z",
                        "thumbnails": {"default": {"url": "http://example.com/thumb.jpg"}},
                    },
                }
            ]
        }

        provider = SearchProvider(mock_client)
        results = await provider.search("gaming", region="BR")

        assert isinstance(results, list)
        assert len(results) == 1
        assert results[0]["video_id"] == "vid1"
        assert results[0]["title"] == "Test Video"


@pytest.mark.asyncio
class TestYouTubeTrendingProvider:
    """Tests for YouTubeTrendingProvider (FIX08 - WS04)."""

    async def test_collect_returns_evidence_record_with_available_status(self):
        """Should return AVAILABLE EvidenceRecord when trending fetch succeeds."""
        mock_client = MagicMock()
        mock_client.service.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": "trending_vid1",
                    "snippet": {
                        "title": "Trending Gaming Video",
                        "channelTitle": "Big Channel",
                        "publishedAt": "2026-01-01T00:00:00Z",
                    },
                    "statistics": {
                        "viewCount": "1000000",
                        "likeCount": "50000",
                    },
                }
            ]
        }

        provider = YouTubeTrendingProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.AVAILABLE
        assert record.payload["items"]
        assert record.confidence == 0.85

    async def test_missing_statistics_remain_null(self):
        mock_client = MagicMock()
        mock_client.service.videos.return_value.list.return_value.execute.return_value = {
            "items": [{"id": "trend", "snippet": {"title": "Trending"}, "statistics": {}}]
        }

        record = await YouTubeTrendingProvider(mock_client).collect("target")

        assert record.payload["items"][0]["views"] is None
        assert record.payload["items"][0]["likes"] is None

    async def test_trending_returns_list_with_statistics(self):
        """TrendingProvider.trending should return videos with view/like counts."""
        mock_client = MagicMock()
        mock_client.service.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": "trending_vid1",
                    "snippet": {
                        "title": "Trending Video",
                        "channelTitle": "Channel",
                        "publishedAt": "2026-01-01T00:00:00Z",
                    },
                    "statistics": {
                        "viewCount": "1000000",
                        "likeCount": "50000",
                    },
                }
            ]
        }

        provider = TrendingProvider(mock_client)
        results = await provider.trending(region="BR")

        assert isinstance(results, list)
        assert results[0]["views"] == 1000000
        assert results[0]["likes"] == 50000


@pytest.mark.asyncio
class TestChannelHistoryProvider:
    """Tests for ChannelHistoryProvider (FIX08 - WS04)."""

    async def test_collect_returns_evidence_record_with_channel_data(self):
        """Should return AVAILABLE EvidenceRecord with channel history data."""
        mock_client = MagicMock()
        mock_channel = MagicMock()
        mock_channel.name = "Test Channel"
        mock_channel.youtube_channel_id = "ch_123"
        mock_channel.subscriber_count = 1000
        mock_channel.video_count = 50
        mock_channel.view_count = 100000
        mock_channel.uploads_playlist_id = "uploads_123"
        mock_client.get_authenticated_channel = AsyncMock(return_value=mock_channel)
        mock_client.list_channel_videos = AsyncMock(
            return_value=(
                [
                    MagicMock(
                        youtube_video_id="vid1",
                        title="Recent Video",
                    )
                ],
                1,
            )
        )
        mock_client.enrich_video_metadata = AsyncMock(
            return_value={
                "vid1": MagicMock(
                    youtube_video_id="vid1",
                    title="Recent Video",
                    view_count=1000,
                    like_count=100,
                    published_at="2026-01-01T00:00:00Z",
                )
            }
        )

        provider = ChannelHistoryProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.AVAILABLE
        assert record.payload["channel"] == "Test Channel"
        assert record.payload["subscriber_count"] == 1000
        assert record.confidence == 0.9

    async def test_collect_returns_unavailable_on_no_uploads_playlist(self):
        """Should return UNAVAILABLE when channel has no uploads playlist."""
        mock_client = MagicMock()
        mock_client.get_authenticated_channel = AsyncMock(
            return_value=MagicMock(
                name="Test Channel",
                uploads_playlist_id=None,
            )
        )

        provider = ChannelHistoryProvider(mock_client)
        record = await provider.collect("test_video_id")

        assert record.status == EvidenceStatus.UNAVAILABLE

    async def test_trends_returns_channel_videos_with_metrics(self):
        """WebTrendProvider.trends should return channel videos with stats."""
        mock_client = MagicMock()
        mock_client.get_authenticated_channel = AsyncMock(
            return_value=MagicMock(uploads_playlist_id="uploads_123")
        )
        mock_client.list_channel_videos = AsyncMock(
            return_value=(
                [
                    MagicMock(
                        youtube_video_id="vid1",
                        title="Video 1",
                    )
                ],
                1,
            )
        )
        mock_client.enrich_video_metadata = AsyncMock(
            return_value={
                "vid1": MagicMock(
                    youtube_video_id="vid1",
                    title="Video 1",
                    view_count=5000,
                    like_count=200,
                    published_at="2026-01-01T00:00:00Z",
                )
            }
        )

        provider = WebTrendProvider(mock_client)
        results = await provider.trends(query="test")

        assert isinstance(results, list)
        assert results[0]["views"] == 5000
        assert results[0]["likes"] == 200
