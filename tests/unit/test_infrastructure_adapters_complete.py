"""Complete infrastructure adapters tests — ETAPA 11: INFRASTRUCTURE >= 90%."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.infrastructure.video.ffprobe import FFProbeError, FFProbeWrapper, VideoProbeResult
from src.infrastructure.youtube.youtube_client import YouTubeApiError, YouTubeClient
from src.infrastructure.youtube.youtube_oauth import SCOPES, YouTubeOAuthClient


@pytest.mark.unit
class TestYouTubeClient:
    """Test suite for YouTubeClient."""

    @pytest.fixture
    def mock_credentials(self):
        """Create mock credentials."""
        return MagicMock()

    @pytest.fixture
    def mock_service(self):
        """Create mock YouTube service."""
        return MagicMock()

    @pytest.fixture
    def youtube_client(self, mock_credentials, mock_service):
        """Create YouTube client with mocked service."""
        with patch("src.infrastructure.youtube.youtube_client.build") as mock_build:
            mock_build.return_value = mock_service
            return YouTubeClient(mock_credentials)

    # ========================================================================
    # TEST: GET AUTHENTICATED CHANNEL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_authenticated_channel_success(self, youtube_client, mock_service):
        """Test successfully retrieving authenticated channel."""
        mock_list = MagicMock()
        mock_service.channels.return_value.list.return_value = mock_list
        mock_list.execute.return_value = {
            "items": [
                {
                    "id": "UCtest123",
                    "snippet": {
                        "title": "Test Channel",
                        "description": "A test channel",
                    },
                }
            ]
        }

        result = await youtube_client.get_authenticated_channel()

        assert result["youtube_channel_id"] == "UCtest123"
        assert result["name"] == "Test Channel"
        assert result["description"] == "A test channel"

    @pytest.mark.asyncio
    async def test_get_authenticated_channel_no_items(self, youtube_client, mock_service):
        """Test error when no channel found."""
        mock_list = MagicMock()
        mock_service.channels.return_value.list.return_value = mock_list
        mock_list.execute.return_value = {"items": []}

        with pytest.raises(YouTubeApiError, match="No authenticated channel found"):
            await youtube_client.get_authenticated_channel()

    @pytest.mark.asyncio
    async def test_get_authenticated_channel_api_error(self, youtube_client, mock_service):
        """Test error handling in get_authenticated_channel."""
        mock_list = MagicMock()
        mock_service.channels.return_value.list.return_value = mock_list
        mock_list.execute.side_effect = Exception("API error")

        with pytest.raises(YouTubeApiError, match="Failed to get channel"):
            await youtube_client.get_authenticated_channel()

    # ========================================================================
    # TEST: LIST VIDEOS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_list_videos_success(self, youtube_client, mock_service):
        """Test successfully listing videos."""
        mock_search = MagicMock()
        mock_service.search.return_value.list.return_value = mock_search
        mock_search.execute.return_value = {
            "items": [
                {
                    "id": {"kind": "youtube#video", "videoId": "vid1"},
                    "snippet": {
                        "title": "Video 1",
                        "description": "First video",
                        "publishedAt": "2024-01-01T00:00:00Z",
                    },
                },
                {
                    "id": {"kind": "youtube#video", "videoId": "vid2"},
                    "snippet": {
                        "title": "Video 2",
                        "description": "Second video",
                        "publishedAt": "2024-01-02T00:00:00Z",
                    },
                },
            ],
            "nextPageToken": None,
        }

        result = await youtube_client.list_videos("channel123", max_results=50)

        assert len(result) == 2
        assert result[0]["youtube_video_id"] == "vid1"
        assert result[1]["youtube_video_id"] == "vid2"

    @pytest.mark.asyncio
    async def test_list_videos_empty(self, youtube_client, mock_service):
        """Test listing videos when channel has no videos."""
        mock_search = MagicMock()
        mock_service.search.return_value.list.return_value = mock_search
        mock_search.execute.return_value = {
            "items": [],
            "nextPageToken": None,
        }

        result = await youtube_client.list_videos("channel123", max_results=50)

        assert result == []

    @pytest.mark.asyncio
    async def test_list_videos_pagination(self, youtube_client, mock_service):
        """Test video listing with pagination."""
        mock_search = MagicMock()
        mock_service.search.return_value.list.return_value = mock_search

        # First page
        mock_search.execute.side_effect = [
            {
                "items": [
                    {
                        "id": {"kind": "youtube#video", "videoId": f"vid{i}"},
                        "snippet": {
                            "title": f"Video {i}",
                            "description": f"Video {i}",
                            "publishedAt": "2024-01-01T00:00:00Z",
                        },
                    }
                    for i in range(1, 6)
                ],
                "nextPageToken": "page2",
            },
            # Second page
            {
                "items": [
                    {
                        "id": {"kind": "youtube#video", "videoId": f"vid{i}"},
                        "snippet": {
                            "title": f"Video {i}",
                            "description": f"Video {i}",
                            "publishedAt": "2024-01-01T00:00:00Z",
                        },
                    }
                    for i in range(6, 11)
                ],
                "nextPageToken": None,
            },
        ]

        result = await youtube_client.list_videos("channel123", max_results=10)

        assert len(result) == 10

    @pytest.mark.asyncio
    async def test_list_videos_api_error(self, youtube_client, mock_service):
        """Test error handling in list_videos."""
        mock_search = MagicMock()
        mock_service.search.return_value.list.return_value = mock_search
        mock_search.execute.side_effect = Exception("API error")

        with pytest.raises(YouTubeApiError, match="Failed to list videos"):
            await youtube_client.list_videos("channel123")

    # ========================================================================
    # TEST: GET VIDEO DURATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_video_duration_success(self, youtube_client, mock_service):
        """Test successfully retrieving video duration."""
        mock_videos = MagicMock()
        mock_service.videos.return_value.list.return_value = mock_videos
        mock_videos.execute.return_value = {
            "items": [
                {
                    "contentDetails": {
                        "duration": "PT1H30M45S"  # 1 hour 30 min 45 sec
                    }
                }
            ]
        }

        result = await youtube_client.get_video_duration("vid123")

        assert result == 5445.0  # 1*3600 + 30*60 + 45

    @pytest.mark.asyncio
    async def test_get_video_duration_not_found(self, youtube_client, mock_service):
        """Test error when video not found."""
        mock_videos = MagicMock()
        mock_service.videos.return_value.list.return_value = mock_videos
        mock_videos.execute.return_value = {"items": []}

        with pytest.raises(YouTubeApiError, match="Video not found"):
            await youtube_client.get_video_duration("vid123")

    @pytest.mark.asyncio
    async def test_get_video_duration_api_error(self, youtube_client, mock_service):
        """Test error handling in get_video_duration."""
        mock_videos = MagicMock()
        mock_service.videos.return_value.list.return_value = mock_videos
        mock_videos.execute.side_effect = Exception("API error")

        with pytest.raises(YouTubeApiError, match="Failed to get video duration"):
            await youtube_client.get_video_duration("vid123")

    # ========================================================================
    # TEST: PARSE DURATION
    # ========================================================================

    @pytest.mark.parametrize(
        "duration_str,expected",
        [
            ("PT0S", 0.0),
            ("PT30S", 30.0),
            ("PT1M", 60.0),
            ("PT1M30S", 90.0),
            ("PT1H", 3600.0),
            ("PT1H30M", 5400.0),
            ("PT1H30M45S", 5445.0),
            ("PT2H15M30S", 8130.0),
        ],
    )
    def test_parse_duration_various_formats(self, duration_str, expected):
        """Test parsing various ISO 8601 duration formats."""
        result = YouTubeClient._parse_duration(duration_str)
        assert result == expected

    def test_parse_duration_invalid(self):
        """Test parsing invalid duration string."""
        result = YouTubeClient._parse_duration("INVALID")
        assert result == 0.0


@pytest.mark.unit
class TestYouTubeOAuthClient:
    """Test suite for YouTubeOAuthClient."""

    @pytest.fixture
    def mock_secret_provider(self):
        """Create mock secret provider."""
        return AsyncMock()

    @pytest.fixture
    def oauth_client(self, mock_secret_provider):
        """Create OAuth client."""
        return YouTubeOAuthClient(mock_secret_provider)

    # ========================================================================
    # TEST: GET AUTHENTICATED SERVICE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_authenticated_service_success(self, oauth_client, mock_secret_provider):
        """Test successfully getting authenticated service."""
        mock_secret_provider.get.side_effect = lambda key: {
            "YT_REFRESH_TOKEN": "refresh123",
            "YT_CLIENT_ID": "client123",
            "YT_CLIENT_SECRET": "secret123",
        }.get(key)

        with patch("src.infrastructure.youtube.youtube_oauth.Credentials") as mock_creds_cls:
            mock_creds = MagicMock()
            mock_creds.valid = True
            mock_creds_cls.return_value = mock_creds

            result = await oauth_client.get_authenticated_service()

            assert result == mock_creds

    @pytest.mark.asyncio
    async def test_get_authenticated_service_missing_token(
        self, oauth_client, mock_secret_provider
    ):
        """Test error when refresh token missing."""
        mock_secret_provider.get.side_effect = Exception("Token not found")

        with pytest.raises(RuntimeError):
            await oauth_client.get_authenticated_service()

    @pytest.mark.asyncio
    async def test_get_authenticated_service_refresh(self, oauth_client, mock_secret_provider):
        """Test credential refresh when needed."""
        mock_secret_provider.get.side_effect = lambda key: {
            "YT_REFRESH_TOKEN": "refresh123",
            "YT_CLIENT_ID": "client123",
            "YT_CLIENT_SECRET": "secret123",
        }.get(key)

        with (
            patch("src.infrastructure.youtube.youtube_oauth.Credentials") as mock_creds_cls,
            patch("src.infrastructure.youtube.youtube_oauth.Request"),
        ):
            mock_creds = MagicMock()
            mock_creds.valid = False
            mock_creds.expired = True
            mock_creds.refresh_token = "refresh123"
            mock_creds_cls.return_value = mock_creds

            result = await oauth_client.get_authenticated_service()

            # Verify refresh was called
            mock_creds.refresh.assert_called_once()

    # ========================================================================
    # TEST: AUTHENTICATE USER
    # ========================================================================

    @pytest.mark.asyncio
    async def test_authenticate_user_file_not_found(self, oauth_client):
        """Test error when client secrets file not found."""
        with pytest.raises(FileNotFoundError, match="Client secrets file not found"):
            await oauth_client.authenticate_user("/nonexistent/file.json")

    @pytest.mark.asyncio
    async def test_authenticate_user_success(self, oauth_client, mock_secret_provider, tmp_path):
        """Test successful user authentication."""
        # Create a temporary client secrets file
        secrets_file = tmp_path / "client_secret.json"
        secrets_file.write_text(
            json.dumps(
                {
                    "installed": {
                        "client_id": "test_client_id",
                        "client_secret": "test_secret",
                    }
                }
            )
        )

        with patch("src.infrastructure.youtube.youtube_oauth.InstalledAppFlow") as mock_flow_cls:
            mock_flow = MagicMock()
            mock_creds = MagicMock()
            mock_creds.refresh_token = "refresh123"
            mock_creds.client_id = "client123"
            mock_creds.client_secret = "secret123"
            mock_flow.run_local_server.return_value = mock_creds
            mock_flow_cls.from_client_secrets_file.return_value = mock_flow

            await oauth_client.authenticate_user(str(secrets_file))

            # Verify tokens were saved
            assert mock_secret_provider.set.call_count == 3

    # ========================================================================
    # TEST: SCOPES
    # ========================================================================

    def test_scopes_defined(self):
        """Test that OAuth scopes are properly defined (read-only by default, T09)."""
        assert "https://www.googleapis.com/auth/youtube.readonly" in SCOPES
        assert "https://www.googleapis.com/auth/youtube" not in SCOPES
        assert len(SCOPES) == 1


@pytest.mark.unit
class TestFFProbeWrapper:
    """Test suite for FFProbeWrapper."""

    # ========================================================================
    # TEST: PROBE VIDEO SUCCESS
    # ========================================================================

    def test_probe_video_success(self):
        """Test successfully probing a video file."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {
                            "duration": "1800.5",
                            "bit_rate": "5000000",
                        },
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1920,
                                "height": 1080,
                                "r_frame_rate": "60/1",
                            },
                            {
                                "codec_type": "audio",
                                "codec_name": "aac",
                            },
                        ],
                    }
                ),
                stderr="",
            )

            result = FFProbeWrapper.probe_video("/tmp/video.mp4")

            assert result.duration_seconds == 1800.5
            assert result.width == 1920
            assert result.height == 1080
            assert result.fps == 60.0
            assert result.codec_video == "h264"
            assert result.codec_audio == "aac"
            assert result.has_audio is True
            assert result.bitrate_kbps == 5000

    def test_probe_video_no_audio(self):
        """Test probing video without audio track."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {
                            "duration": "1800.0",
                            "bit_rate": "4000000",
                        },
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1280,
                                "height": 720,
                                "r_frame_rate": "30/1",
                            }
                        ],
                    }
                ),
                stderr="",
            )

            result = FFProbeWrapper.probe_video("/tmp/video.mp4")

            assert result.has_audio is False
            assert result.codec_audio == "none"

    def test_probe_video_fractional_fps(self):
        """Test probing video with fractional FPS (e.g., 23.976)."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {
                            "duration": "1800.0",
                            "bit_rate": "4000000",
                        },
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1920,
                                "height": 1080,
                                "r_frame_rate": "24000/1001",  # 23.976 fps
                            }
                        ],
                    }
                ),
                stderr="",
            )

            result = FFProbeWrapper.probe_video("/tmp/video.mp4")

            assert abs(result.fps - 23.976) < 0.01

    # ========================================================================
    # TEST: PROBE VIDEO ERRORS
    # ========================================================================

    def test_probe_video_file_not_found(self):
        """Test error when video file doesn't exist."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1,
                stdout="",
                stderr="File not found",
            )

            with pytest.raises(FFProbeError, match="FFprobe failed"):
                FFProbeWrapper.probe_video("/nonexistent/video.mp4")

    def test_probe_video_no_video_stream(self):
        """Test error when no video stream found."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {"duration": "1800.0"},
                        "streams": [
                            {
                                "codec_type": "audio",
                                "codec_name": "aac",
                            }
                        ],
                    }
                ),
                stderr="",
            )

            with pytest.raises(FFProbeError, match="No video stream found"):
                FFProbeWrapper.probe_video("/tmp/audio.mp3")

    def test_probe_video_timeout(self):
        """Test timeout error."""
        with patch("subprocess.run") as mock_run:
            mock_run.side_effect = __import__("subprocess").TimeoutExpired("ffprobe", 30)

            with pytest.raises(FFProbeError, match="FFprobe timeout"):
                FFProbeWrapper.probe_video("/tmp/video.mp4")

    def test_probe_video_invalid_json(self):
        """Test error with invalid JSON output."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout="INVALID JSON",
                stderr="",
            )

            with pytest.raises(FFProbeError, match="Failed to parse FFprobe output"):
                FFProbeWrapper.probe_video("/tmp/video.mp4")

    def test_probe_video_missing_format(self):
        """Test error when format section missing."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1920,
                                "height": 1080,
                                "r_frame_rate": "30/1",
                            }
                        ]
                    }
                ),
                stderr="",
            )

            with pytest.raises(FFProbeError, match="Failed to parse FFprobe output"):
                FFProbeWrapper.probe_video("/tmp/video.mp4")

    # ========================================================================
    # TEST: FFPROBE COMMAND CONSTRUCTION
    # ========================================================================

    def test_probe_video_calls_ffprobe(self):
        """Test that probe_video calls ffprobe with correct command."""
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {"duration": "1800.0", "bit_rate": "4000000"},
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1920,
                                "height": 1080,
                                "r_frame_rate": "30/1",
                            }
                        ],
                    }
                ),
                stderr="",
            )

            FFProbeWrapper.probe_video("/tmp/video.mp4")

            # Verify ffprobe was called
            mock_run.assert_called_once()
            args = mock_run.call_args[0][0]
            assert args[0] == "ffprobe"
            assert "/tmp/video.mp4" in args

    # ========================================================================
    # TEST: VIDEO PROBE RESULT DATACLASS
    # ========================================================================

    def test_video_probe_result_creation(self):
        """Test VideoProbeResult dataclass creation."""
        result = VideoProbeResult(
            duration_seconds=1800.0,
            width=1920,
            height=1080,
            fps=60.0,
            codec_video="h264",
            codec_audio="aac",
            bitrate_kbps=5000,
            has_audio=True,
        )

        assert result.duration_seconds == 1800.0
        assert result.width == 1920
        assert result.height == 1080
        assert result.fps == 60.0
        assert result.codec_video == "h264"
        assert result.codec_audio == "aac"
        assert result.bitrate_kbps == 5000
        assert result.has_audio is True
