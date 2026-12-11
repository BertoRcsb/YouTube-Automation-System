"""Tests for YouTubeAnalyticsClient."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient


@pytest.fixture
def mock_credentials():
    """Create mock credentials."""
    return MagicMock()


@pytest.fixture
def analytics_client(mock_credentials):
    """Create YouTubeAnalyticsClient with mocked build."""
    with patch("src.infrastructure.youtube.youtube_analytics_client.build") as mock_build:
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        client = YouTubeAnalyticsClient(mock_credentials)
        client._service = mock_service
        return client


class TestGetVideoMetrics:
    """Tests for get_video_metrics method."""

    @pytest.mark.asyncio
    async def test_get_video_metrics_maps_columns_to_rows(self, analytics_client):
        """Test that column headers are correctly mapped to row values."""
        # Setup mock response
        mock_response = {
            "columnHeaders": [
                {"name": "video"},
                {"name": "views"},
                {"name": "impressions"},
                {"name": "impressionsClickThroughRate"},
            ],
            "rows": [
                ["vid1", 100, 500, 0.08],
                ["vid2", 200, 1000, 0.05],
            ],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        # Call method
        result = await analytics_client.get_video_metrics(
            ["vid1", "vid2"], date(2026, 1, 1), date(2026, 1, 31)
        )

        # Verify result
        assert len(result) == 2
        assert result[0] == {
            "video": "vid1",
            "views": 100,
            "impressions": 500,
            "impressionsClickThroughRate": 0.08,
        }
        assert result[1] == {
            "video": "vid2",
            "views": 200,
            "impressions": 1000,
            "impressionsClickThroughRate": 0.05,
        }

    @pytest.mark.asyncio
    async def test_get_video_metrics_with_all_metrics(self, analytics_client):
        """Test with all supported metrics."""
        mock_response = {
            "columnHeaders": [
                {"name": "video"},
                {"name": "views"},
                {"name": "estimatedMinutesWatched"},
                {"name": "averageViewDuration"},
                {"name": "averageViewPercentage"},
                {"name": "subscribersGained"},
                {"name": "likes"},
                {"name": "comments"},
                {"name": "shares"},
            ],
            "rows": [
                ["vid1", 1000, 5000, 180, 0.75, 50, 120, 14, 9],
            ],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_video_metrics(
            ["vid1"], date(2026, 1, 1), date(2026, 1, 31)
        )

        assert len(result) == 1
        assert result[0]["video"] == "vid1"
        assert result[0]["views"] == 1000
        assert result[0]["estimatedMinutesWatched"] == 5000
        assert result[0]["averageViewDuration"] == 180
        assert result[0]["averageViewPercentage"] == 0.75
        assert result[0]["subscribersGained"] == 50
        assert result[0]["likes"] == 120
        assert result[0]["comments"] == 14
        assert result[0]["shares"] == 9

    @pytest.mark.asyncio
    async def test_get_video_metrics_does_not_request_impression_metrics(
        self, analytics_client
    ):
        """The API rejects impression identifiers for this report with HTTP 400."""
        analytics_client._service.reports().query().execute.return_value = {
            "columnHeaders": [{"name": "video"}, {"name": "views"}],
            "rows": [["vid1", 10]],
        }

        await analytics_client.get_video_metrics(
            ["vid1"], date(2026, 1, 1), date(2026, 1, 31)
        )

        requested = analytics_client._service.reports().query.call_args.kwargs["metrics"]
        assert "impressions" not in requested
        assert "impressionsClickThroughRate" not in requested
        assert "averageViewPercentage" in requested

    @pytest.mark.asyncio
    async def test_get_video_metrics_empty_rows(self, analytics_client):
        """Test handling of empty rows."""
        mock_response = {
            "columnHeaders": [{"name": "video"}, {"name": "views"}],
            "rows": [],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_video_metrics(
            ["vid1"], date(2026, 1, 1), date(2026, 1, 31)
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_get_video_metrics_exception_propagates(self, analytics_client):
        """Test that exceptions from execute() propagate."""
        analytics_client._service.reports().query().execute.side_effect = Exception(
            "quota exceeded"
        )

        with pytest.raises(Exception, match="quota exceeded"):
            await analytics_client.get_video_metrics(
                ["vid1"], date(2026, 1, 1), date(2026, 1, 31)
            )


class TestGetTrafficSources:
    """Tests for get_traffic_sources method."""

    @pytest.mark.asyncio
    async def test_get_traffic_sources_maps_columns_to_rows(self, analytics_client):
        """Test that traffic sources are correctly mapped."""
        mock_response = {
            "columnHeaders": [
                {"name": "insightTrafficSourceType"},
                {"name": "views"},
            ],
            "rows": [
                ["DIRECT", 100],
                ["DISCOVERY", 50],
                ["EMBEDDED", 75],
            ],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_traffic_sources(
            "vid1", date(2026, 1, 1), date(2026, 1, 31)
        )

        assert result["video_id"] == "vid1"
        assert len(result["rows"]) == 3
        assert result["rows"][0] == {
            "insightTrafficSourceType": "DIRECT",
            "views": 100,
        }
        assert result["rows"][1] == {
            "insightTrafficSourceType": "DISCOVERY",
            "views": 50,
        }
        assert result["rows"][2] == {
            "insightTrafficSourceType": "EMBEDDED",
            "views": 75,
        }

    @pytest.mark.asyncio
    async def test_get_traffic_sources_empty_rows(self, analytics_client):
        """Test handling of empty traffic sources."""
        mock_response = {
            "columnHeaders": [
                {"name": "insightTrafficSourceType"},
                {"name": "views"},
            ],
            "rows": [],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_traffic_sources(
            "vid1", date(2026, 1, 1), date(2026, 1, 31)
        )

        assert result["video_id"] == "vid1"
        assert result["rows"] == []

    @pytest.mark.asyncio
    async def test_get_traffic_sources_exception_propagates(self, analytics_client):
        """Test that exceptions from execute() propagate."""
        analytics_client._service.reports().query().execute.side_effect = Exception(
            "video not found"
        )

        with pytest.raises(Exception, match="video not found"):
            await analytics_client.get_traffic_sources(
                "vid1", date(2026, 1, 1), date(2026, 1, 31)
            )


class TestGetRetention:
    """Tests for get_retention method."""

    @pytest.mark.asyncio
    async def test_get_retention_maps_columns_to_rows(self, analytics_client):
        """Test that retention data is correctly mapped."""
        mock_response = {
            "columnHeaders": [
                {"name": "elapsedVideoTimeRatio"},
                {"name": "audienceWatchRatio"},
            ],
            "rows": [
                [0.0, 1.0],
                [0.25, 0.85],
                [0.5, 0.65],
                [0.75, 0.45],
                [1.0, 0.15],
            ],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_retention("vid1")

        assert len(result) == 5
        assert result[0] == {
            "elapsedVideoTimeRatio": 0.0,
            "audienceWatchRatio": 1.0,
        }
        assert result[2] == {
            "elapsedVideoTimeRatio": 0.5,
            "audienceWatchRatio": 0.65,
        }
        assert result[4] == {
            "elapsedVideoTimeRatio": 1.0,
            "audienceWatchRatio": 0.15,
        }

    @pytest.mark.asyncio
    async def test_get_retention_empty_rows(self, analytics_client):
        """Test handling of empty retention data."""
        mock_response = {
            "columnHeaders": [
                {"name": "elapsedVideoTimeRatio"},
                {"name": "audienceWatchRatio"},
            ],
            "rows": [],
        }

        analytics_client._service.reports().query().execute.return_value = mock_response

        result = await analytics_client.get_retention("vid1")

        assert result == []

    @pytest.mark.asyncio
    async def test_get_retention_exception_propagates(self, analytics_client):
        """Test that exceptions from execute() propagate."""
        analytics_client._service.reports().query().execute.side_effect = Exception(
            "invalid video"
        )

        with pytest.raises(Exception, match="invalid video"):
            await analytics_client.get_retention("vid1")
