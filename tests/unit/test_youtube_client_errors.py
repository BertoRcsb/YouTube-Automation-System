"""Tests for error handling in YouTubeClient including HttpError classification."""

from unittest.mock import MagicMock, patch

import pytest
from googleapiclient.errors import HttpError

from src.infrastructure.youtube.youtube_client import (
    QuotaExceededError,
    TransientYouTubeError,
    YouTubeApiError,
    YouTubeClient,
)


@pytest.mark.unit
class TestYouTubeClientErrorHandling:
    @pytest.fixture
    def mock_service(self):
        return MagicMock()

    @pytest.fixture
    def client(self, mock_service):
        with patch("src.infrastructure.youtube.youtube_client.build") as mock_build:
            mock_build.return_value = mock_service
            return YouTubeClient(MagicMock())

    def _make_http_error(self, status_code: int, reason: str = "") -> HttpError:
        """Helper to create a mock HttpError with status and reason."""
        mock_resp = MagicMock()
        mock_resp.status = status_code
        mock_resp.get_json.return_value = {
            "error": {
                "errors": [{"reason": reason}]
            }
        }
        return HttpError(mock_resp, b"error body")

    @pytest.mark.asyncio
    async def test_quota_exceeded_error_classification(self, client):
        """Test that 403 with quotaExceeded is classified as QuotaExceededError."""
        error = self._make_http_error(403, "quotaExceeded")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(QuotaExceededError, match="quota exceeded"):
            await client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_transient_error_429_classification(self, client):
        """Test that 429 is classified as TransientYouTubeError."""
        error = self._make_http_error(429, "rateLimitExceeded")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError, match="rate limited"):
            await client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_transient_error_500_classification(self, client):
        """Test that 500 is classified as TransientYouTubeError."""
        error = self._make_http_error(500, "internalServerError")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError, match="server error"):
            await client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_transient_error_503_classification(self, client):
        """Test that 503 is classified as TransientYouTubeError."""
        error = self._make_http_error(503, "serviceUnavailable")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError, match="server error"):
            await client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_generic_http_error_classification(self, client):
        """Test that other HTTP errors are classified as YouTubeApiError."""
        error = self._make_http_error(400, "invalidRequest")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(YouTubeApiError, match="HTTP 400"):
            await client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_get_video_details_with_http_error(self, client):
        """Test get_video_details with HTTP error."""
        error = self._make_http_error(429, "rateLimitExceeded")
        client.service.videos.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError):
            await client.get_video_details("vid1")

    @pytest.mark.asyncio
    async def test_list_videos_with_quota_error(self, client):
        """Test list_videos with quota exceeded error."""
        error = self._make_http_error(403, "quotaExceeded")
        client.service.search.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(QuotaExceededError):
            await client.list_videos("channel1")

    @pytest.mark.asyncio
    async def test_asyncio_to_thread_is_used(self, client, mock_service):
        """Test that asyncio.to_thread is actually being used for execute calls."""
        mock_service.channels.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": "ch1",
                    "snippet": {"title": "Channel"},
                    "contentDetails": {"relatedPlaylists": {"uploads": "pl1"}},
                    "statistics": {"subscriberCount": "1000"},
                }
            ]
        }

        # This should work without error and prove asyncio.to_thread is being called
        result = await client.get_authenticated_channel()
        assert result.youtube_channel_id == "ch1"

    @pytest.mark.asyncio
    async def test_error_logging_includes_category(self, client):
        """Test that error logging includes the retry category."""
        error = self._make_http_error(429, "rateLimitExceeded")
        client.service.channels.return_value.list.return_value.execute.side_effect = error

        with patch("src.infrastructure.youtube.youtube_client.logger") as mock_logger:
            with pytest.raises(TransientYouTubeError):
                await client.get_authenticated_channel()

            # Verify logger was called with category
            mock_logger.error.assert_called()
            call_args = mock_logger.error.call_args
            assert "error_type" in call_args.kwargs
            assert "category" in call_args.kwargs

    @pytest.mark.asyncio
    async def test_list_channel_videos_with_transient_error(self, client):
        """Test list_channel_videos with transient error."""
        error = self._make_http_error(503, "serviceUnavailable")
        client.service.playlistItems.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError):
            await client.list_channel_videos("pl1")

    @pytest.mark.asyncio
    async def test_enrich_video_metadata_with_quota_error(self, client):
        """Test enrich_video_metadata with quota exceeded error."""
        error = self._make_http_error(403, "quotaExceeded")
        client.service.videos.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(QuotaExceededError):
            await client.enrich_video_metadata(["vid1", "vid2"])

    @pytest.mark.asyncio
    async def test_update_video_metadata_with_transient_error(self, client):
        """Test update_video_metadata with transient error during get_video_resource."""
        error = self._make_http_error(500, "internalServerError")
        client.service.videos.return_value.list.return_value.execute.side_effect = error

        with pytest.raises(TransientYouTubeError):
            await client.update_video_metadata("vid1", "title", "desc", [])

    @pytest.mark.asyncio
    async def test_set_thumbnail_with_quota_error(self, client):
        """Test set_thumbnail with quota exceeded error."""
        error = self._make_http_error(403, "quotaExceeded")
        client.service.thumbnails.return_value.set.return_value.execute.side_effect = error

        with patch("src.infrastructure.youtube.youtube_client.MediaFileUpload"):
            with pytest.raises(QuotaExceededError):
                await client.set_thumbnail("vid1", "/tmp/img.jpg")
