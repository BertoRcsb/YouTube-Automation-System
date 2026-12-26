from dataclasses import dataclass
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
from src.domain.entities.channel import Channel
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.repositories.channel_repository_impl import (
    ChannelRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)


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


@pytest.mark.integration
class TestSyncChannelPostgres:
    @pytest.mark.asyncio
    async def test_sync_new_channel_new_videos(self, db_session):
        youtube = AsyncMock()
        youtube.get_authenticated_channel.return_value = StubChannelData(
            youtube_channel_id="UCtest123",
            name="Test Channel",
            description="Test description",
            uploads_playlist_id="UUtest123",
        )
        youtube.list_channel_videos.return_value = (
            [
                StubVideoData("vid001", "Video 1", "First video"),
                StubVideoData("vid002", "Video 2", "Second video"),
            ],
            2,
        )
        youtube.enrich_video_metadata.return_value = {
            "vid001": StubVideoData("vid001", "Video 1", "First video", 1800.0),
            "vid002": StubVideoData("vid002", "Video 2", "Second video", 3600.0),
        }

        channel_repo = ChannelRepositoryImpl(db_session)
        video_repo = VideoRepositoryImpl(db_session)
        use_case = SyncChannelUseCase(youtube, channel_repo, video_repo)

        result = await use_case.execute()

        assert result.videos_found == 2
        assert result.created == 2
        assert result.updated == 0
        assert result.unchanged == 0

        channel = await channel_repo.find_by_youtube_id("UCtest123")
        assert channel is not None
        videos = await video_repo.find_by_channel(channel.id)
        assert len(videos) == 2

    @pytest.mark.asyncio
    async def test_sync_idempotency_no_duplicates(self, db_session):
        channel = Channel(
            youtube_channel_id="UCidempotent",
            name="Idempotent Channel",
            description="Test channel",
        )
        channel_repo = ChannelRepositoryImpl(db_session)
        await channel_repo.save(channel)
        video_repo = VideoRepositoryImpl(db_session)
        await video_repo.save(
            Video(
                channel_id=channel.id,
                youtube_video_id="idem_vid001",
                title=Title("Existing Video"),
                description="Existing",
                duration_seconds=1800.0,
            )
        )
        await db_session.commit()

        youtube = AsyncMock()
        youtube.get_authenticated_channel.return_value = StubChannelData(
            youtube_channel_id="UCidempotent",
            name="Idempotent Channel",
            uploads_playlist_id="UUidempotent",
        )
        youtube.list_channel_videos.return_value = (
            [StubVideoData("idem_vid001", "Existing Video", "Existing")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {
            "idem_vid001": StubVideoData("idem_vid001", "Existing Video", "Existing", 1800.0)
        }

        result = await SyncChannelUseCase(youtube, channel_repo, video_repo).execute()

        assert result.created == 0
        assert result.unchanged == 1
        videos = await video_repo.find_by_channel(channel.id)
        assert len(videos) == 1

    @pytest.mark.asyncio
    async def test_sync_metadata_update(self, db_session):
        channel = Channel(
            youtube_channel_id="UCupdate",
            name="Update Channel",
            description="Update",
        )
        channel_repo = ChannelRepositoryImpl(db_session)
        await channel_repo.save(channel)
        video_repo = VideoRepositoryImpl(db_session)
        await video_repo.save(
            Video(
                channel_id=channel.id,
                youtube_video_id="update_vid001",
                title=Title("Old Title"),
                description="Old description",
                duration_seconds=1800.0,
            )
        )
        await db_session.commit()

        youtube = AsyncMock()
        youtube.get_authenticated_channel.return_value = StubChannelData(
            youtube_channel_id="UCupdate",
            name="Update Channel",
            uploads_playlist_id="UUupdate",
        )
        youtube.list_channel_videos.return_value = (
            [StubVideoData("update_vid001", "Updated Title", "Updated description")],
            1,
        )
        youtube.enrich_video_metadata.return_value = {
            "update_vid001": StubVideoData(
                "update_vid001", "Updated Title", "Updated description", 3600.0
            )
        }

        result = await SyncChannelUseCase(youtube, channel_repo, video_repo).execute()

        assert result.updated == 1
        updated = await video_repo.find_by_youtube_id("update_vid001")
        assert updated.title.value == "Updated Title"
        assert updated.duration_seconds == 3600.0

    @pytest.mark.asyncio
    async def test_unique_constraint_and_rollback(self, db_session):
        channel = Channel(
            youtube_channel_id="UCunique",
            name="Unique Channel",
        )
        channel_repo = ChannelRepositoryImpl(db_session)
        await channel_repo.save(channel)
        video_repo = VideoRepositoryImpl(db_session)
        await video_repo.save(
            Video(
                channel_id=channel.id,
                youtube_video_id="unique_vid001",
                title=Title("Unique Video"),
            )
        )
        await db_session.flush()

        with pytest.raises(IntegrityError):
            await db_session.execute(
                text(
                    "INSERT INTO videos (id, channel_id, youtube_video_id, title, source, status, created_at, updated_at) "
                    "VALUES (:id, :channel_id, :youtube_video_id, :title, 'youtube', 'imported', now(), now())"
                ),
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "channel_id": str(channel.id),
                    "youtube_video_id": "unique_vid001",
                    "title": "Unique Video",
                },
            )
            await db_session.commit()
