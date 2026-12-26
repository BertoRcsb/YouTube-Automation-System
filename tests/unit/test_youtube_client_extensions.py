"""Tests for the 5 new YouTubeClient methods: live broadcasts, playlists,
comments, and captions."""

from unittest.mock import MagicMock, patch

import pytest

from src.infrastructure.youtube.youtube_client import YouTubeApiError, YouTubeClient


@pytest.mark.unit
class TestYouTubeClientExtensions:
    @pytest.fixture
    def mock_service(self):
        return MagicMock()

    @pytest.fixture
    def client(self, mock_service):
        with patch("src.infrastructure.youtube.youtube_client.build") as mock_build:
            mock_build.return_value = mock_service
            return YouTubeClient(MagicMock())

    @pytest.mark.asyncio
    async def test_list_live_broadcasts_maps_fields(self, client, mock_service):
        mock_service.liveBroadcasts.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": "bc1",
                    "snippet": {
                        "title": "Live Now",
                        "description": "desc",
                        "scheduledStartTime": "2026-01-01T00:00:00Z",
                        "actualStartTime": "2026-01-01T00:05:00Z",
                    },
                    "status": {"lifeCycleStatus": "live", "privacyStatus": "public"},
                }
            ]
        }

        result = await client.list_live_broadcasts()

        assert result == [
            {
                "broadcast_id": "bc1",
                "title": "Live Now",
                "description": "desc",
                "life_cycle_status": "live",
                "privacy_status": "public",
                "scheduled_start": "2026-01-01T00:00:00Z",
                "actual_start": "2026-01-01T00:05:00Z",
            }
        ]

    @pytest.mark.asyncio
    async def test_list_playlists_paginates(self, client, mock_service):
        page1 = {
            "items": [{"id": "pl1", "snippet": {"title": "Playlist 1"}}],
            "nextPageToken": "tok2",
        }
        page2 = {"items": [{"id": "pl2", "snippet": {"title": "Playlist 2"}}]}
        mock_service.playlists.return_value.list.return_value.execute.side_effect = [page1, page2]

        result = await client.list_playlists()

        assert result == [
            {"playlist_id": "pl1", "title": "Playlist 1"},
            {"playlist_id": "pl2", "title": "Playlist 2"},
        ]
        assert mock_service.playlists.return_value.list.call_count == 2

    @pytest.mark.asyncio
    async def test_add_to_playlist_already_present(self, client, mock_service):
        mock_service.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": [{"contentDetails": {"videoId": "vid1"}}]
        }

        result = await client.add_to_playlist("pl1", "vid1")

        assert result == {"status": "ALREADY_PRESENT", "playlist_id": "pl1", "video_id": "vid1"}
        mock_service.playlistItems.return_value.insert.assert_not_called()

    @pytest.mark.asyncio
    async def test_add_to_playlist_adds_when_missing(self, client, mock_service):
        mock_service.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": []
        }
        mock_service.playlistItems.return_value.insert.return_value.execute.return_value = {
            "id": "item1"
        }

        result = await client.add_to_playlist("pl1", "vid2")

        assert result == {
            "status": "ADDED",
            "playlist_id": "pl1",
            "video_id": "vid2",
            "item_id": "item1",
        }

    @pytest.mark.asyncio
    async def test_insert_comment_returns_id(self, client, mock_service):
        mock_service.commentThreads.return_value.insert.return_value.execute.return_value = {
            "id": "thread1"
        }

        result = await client.insert_comment("vid1", "Great video!")

        assert result == "thread1"

    @pytest.mark.asyncio
    async def test_insert_caption_already_exists(self, client, mock_service):
        mock_service.captions.return_value.list.return_value.execute.return_value = {
            "items": [{"id": "cap1", "snippet": {"language": "pt-BR", "name": ""}}]
        }

        result = await client.insert_caption("vid1", "/tmp/sub.srt")

        assert result == {"status": "ALREADY_EXISTS", "caption_id": "cap1"}
        mock_service.captions.return_value.insert.assert_not_called()

    @pytest.mark.asyncio
    async def test_insert_caption_inserted(self, client, mock_service, tmp_path):
        mock_service.captions.return_value.list.return_value.execute.return_value = {"items": []}
        mock_service.captions.return_value.insert.return_value.execute.return_value = {"id": "cap2"}
        srt_file = tmp_path / "sub.srt"
        srt_file.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n")

        with patch("src.infrastructure.youtube.youtube_client.MediaFileUpload") as mock_media:
            result = await client.insert_caption(str(srt_file), str(srt_file))

        assert result == {"status": "INSERTED", "caption_id": "cap2"}
        mock_media.assert_called_once()

    @pytest.mark.asyncio
    async def test_schedule_video_preserves_status(self, client, mock_service):
        mock_service.videos.return_value.list.return_value.execute.return_value = {
            "items": [{"snippet": {}, "status": {"privacyStatus": "private", "embeddable": True}}]
        }
        mock_service.videos.return_value.update.return_value.execute.return_value = {"id": "vid1"}
        result = await client.schedule_video("vid1", "2099-01-02T12:00:00-03:00")
        assert result == {"id": "vid1"}
        body = mock_service.videos.return_value.update.call_args.kwargs["body"]
        assert body["status"]["embeddable"] is True
        assert body["status"]["publishAt"] == "2099-01-02T15:00:00Z"

    @pytest.mark.asyncio
    async def test_schedule_video_rejects_already_scheduled_video(self, client, mock_service):
        # snippet.publishedAt is always set to the upload time by YouTube, even
        # for private videos -- it must NOT be treated as "already published".
        # The real signal that this video is already scheduled is status.publishAt.
        mock_service.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "snippet": {"publishedAt": "2026-01-01T00:00:00Z"},
                    "status": {"privacyStatus": "private", "publishAt": "2026-01-02T00:00:00Z"},
                }
            ]
        }
        with pytest.raises(YouTubeApiError, match="already been scheduled"):
            await client.schedule_video("vid1", "2099-01-02T12:00:00-03:00")
