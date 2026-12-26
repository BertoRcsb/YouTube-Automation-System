from dataclasses import dataclass
from unittest.mock import AsyncMock

import pytest

from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
from src.domain.entities.channel import Channel
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title


@dataclass
class StubChannelData:
    youtube_channel_id: str
    name: str
    description: str | None = None
    uploads_playlist_id: str | None = None


@dataclass
class StubVideoData:
    youtube_video_id: str
    title: str
    description: str | None = None
    duration_seconds: float | None = None
    privacy_status: str | None = None


@pytest.mark.unit
class TestSyncChannelUseCaseComplete:
    @pytest.fixture
    def channel_repo(self):
        return AsyncMock()

    @pytest.fixture
    def video_repo(self):
        return AsyncMock()

    @pytest.fixture
    def youtube(self):
        return AsyncMock()

    @pytest.fixture
    def sample_channel(self):
        return StubChannelData(
            youtube_channel_id="UCtest123",
            name="Test Gaming Channel",
            description="Test channel",
            uploads_playlist_id="UUtest123",
        )

    @pytest.mark.asyncio
    async def test_sync_new_channel_new_videos(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = (
            [
                StubVideoData("vid_001", "Video 1", "Desc 1"),
                StubVideoData("vid_002", "Video 2", "Desc 2"),
            ],
            2,
        )
        youtube.enrich_video_metadata.return_value = {
            "vid_001": StubVideoData("vid_001", "Video 1", "Desc 1", 1800.0, "public"),
            "vid_002": StubVideoData("vid_002", "Video 2", "Desc 2", 3600.0, "public"),
        }
        channel_repo.find_by_youtube_id.return_value = None
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = []
        video_repo.bulk_upsert = AsyncMock()

        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)
        result = await use_case.execute()

        assert result.videos_found == 2
        assert result.created == 2
        assert result.updated == 0
        assert result.unchanged == 0
        assert result.pages_fetched == 2
        assert result.success is True
        assert channel_repo.save.await_count == 1
        assert video_repo.bulk_upsert.await_count == 1

    @pytest.mark.asyncio
    async def test_sync_idempotency_skips_existing(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = (
            [StubVideoData("vid_001", "Video 1", "Desc 1")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {
            "vid_001": StubVideoData("vid_001", "Video 1", "Desc 1", 1800.0, "public")
        }
        channel = Channel("UCtest123", "Test Gaming Channel", "Test channel", entity_id=None)
        channel_repo.find_by_youtube_id.return_value = channel
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = [
            Video(
                channel_id=channel.id,
                youtube_video_id="vid_001",
                title=Title("Video 1"),
                description="Desc 1",
                duration_seconds=1800.0,
            )
        ]
        video_repo.bulk_upsert = AsyncMock()

        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)
        result = await use_case.execute()

        assert result.created == 0
        assert result.unchanged == 1
        video_repo.bulk_upsert.assert_awaited_once_with([])

    @pytest.mark.asyncio
    async def test_sync_updates_changed_video(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = (
            [StubVideoData("vid_001", "New Title", "New Desc")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {
            "vid_001": StubVideoData("vid_001", "New Title", "New Desc", 3600.0, "private")
        }
        channel = Channel("UCtest123", "Test Gaming Channel", "Test channel")
        channel_repo.find_by_youtube_id.return_value = channel
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = [
            Video(
                channel_id=channel.id,
                youtube_video_id="vid_001",
                title=Title("Video 1 old"),
                description="Old Desc",
                duration_seconds=1800.0,
            )
        ]
        video_repo.bulk_upsert = AsyncMock()

        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)
        result = await use_case.execute()

        assert result.updated == 1
        assert result.created == 0
        assert result.unchanged == 0
        assert video_repo.bulk_upsert.await_count == 1

    @pytest.mark.asyncio
    async def test_sync_zero_videos(self, youtube, channel_repo, video_repo, sample_channel):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = ([], 1)
        youtube.enrich_video_metadata.return_value = {}
        channel_repo.find_by_youtube_id.return_value = None
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = []
        video_repo.bulk_upsert = AsyncMock()

        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)
        result = await use_case.execute()

        assert result.videos_found == 0
        assert result.created == 0
        assert result.success is True

    @pytest.mark.asyncio
    async def test_sync_missing_uploads_playlist_fails(self, youtube, channel_repo, video_repo):
        youtube.get_authenticated_channel.return_value = StubChannelData(
            youtube_channel_id="UCtest123",
            name="Test Channel",
            uploads_playlist_id=None,
        )

        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)

        with pytest.raises(Exception, match="uploads playlist"):
            await use_case.execute()

    @pytest.mark.asyncio
    async def test_sync_updates_existing_channel(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = StubChannelData(
            youtube_channel_id=sample_channel.youtube_channel_id,
            name="Updated Name",
            description="Updated description",
            uploads_playlist_id="UUtest123",
        )
        youtube.list_channel_videos.return_value = ([], 1)
        youtube.enrich_video_metadata.return_value = {}
        existing_channel = Channel(
            youtube_channel_id=sample_channel.youtube_channel_id,
            name="Old Name",
            description="Old description",
        )
        channel_repo.find_by_youtube_id.return_value = existing_channel
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = []
        video_repo.bulk_upsert = AsyncMock()

        result = await SyncChannelUseCase(youtube, channel_repo, video_repo).execute()

        assert result.created == 0
        channel_repo.save.assert_awaited_once()
        assert existing_channel.name == "Updated Name"
        assert existing_channel.description == "Updated description"

    @pytest.mark.asyncio
    async def test_sync_bulk_upsert_fallback_to_save(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = (
            [StubVideoData("", "", "")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {}
        channel_repo.find_by_youtube_id.return_value = None
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = []
        video_repo.bulk_upsert = AsyncMock(side_effect=AttributeError())
        video_repo.save = AsyncMock()

        result = await SyncChannelUseCase(youtube, channel_repo, video_repo).execute()

        assert result.created == 1
        video_repo.save.assert_awaited()

    @pytest.mark.asyncio
    async def test_sync_bulk_upsert_error_maps_to_database_error(
        self, youtube, channel_repo, video_repo, sample_channel
    ):
        youtube.get_authenticated_channel.return_value = sample_channel
        youtube.list_channel_videos.return_value = (
            [StubVideoData("vid_fail", "Video fail", "Desc")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {
            "vid_fail": StubVideoData("vid_fail", "Video fail", "Desc", 120.0)
        }
        channel_repo.find_by_youtube_id.return_value = None
        channel_repo.save = AsyncMock()
        video_repo.find_by_channel.return_value = []
        video_repo.bulk_upsert = AsyncMock(side_effect=Exception("db down"))

        with pytest.raises(Exception, match="db down"):
            await SyncChannelUseCase(youtube, channel_repo, video_repo).execute()
