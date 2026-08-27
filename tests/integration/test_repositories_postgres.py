"""Integration tests for repositories against real PostgreSQL."""

from uuid import uuid4

import pytest

from src.domain.entities.channel import Channel
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.publication import Publication
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.channel_repository_impl import (
    ChannelRepositoryImpl,
)
from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)


@pytest.mark.integration
class TestVideoRepositoryPostgres:
    """Integration tests for VideoRepositoryImpl with PostgreSQL."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve_video(self, db_session):
        """Test saving and retrieving a video."""
        repo = VideoRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCvideo001",
            name="Video Channel",
            description="Channel for video repo tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="test_video_001",
            title=Title("Test Video"),
            game="arma-reforger",
            description="A test video",
            duration_seconds=1800.0,
        )

        await repo.save(video)

        retrieved = await repo.find_by_id(video.id.value)
        assert retrieved is not None
        assert retrieved.youtube_video_id == "test_video_001"
        assert retrieved.title == video.title

    @pytest.mark.asyncio
    async def test_find_by_youtube_id(self, db_session):
        """Test finding video by YouTube ID."""
        repo = VideoRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCvideo002",
            name="Video Channel 2",
            description="Channel for video repo tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="yt_unique_123",
            title=Title("YouTube Video"),
            game="arma-reforger",
            description="Test",
            duration_seconds=1800.0,
        )

        await repo.save(video)

        found = await repo.find_by_youtube_id("yt_unique_123")
        assert found is not None
        assert found.id == video.id

    @pytest.mark.asyncio
    async def test_find_nonexistent_video(self, db_session):
        """Test finding nonexistent video returns None."""
        repo = VideoRepositoryImpl(db_session)
        found = await repo.find_by_id(uuid4())
        assert found is None

    @pytest.mark.asyncio
    async def test_video_unique_constraint_youtube_id(self, db_session):
        """Test that YouTube ID must be unique."""
        repo = VideoRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCdup789v",
            name="Video Channel 3",
            description="Channel for video repo tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video1 = Video(
            channel_id=channel.id,
            youtube_video_id="duplicate_123",
            title=Title("Video 1"),
            game="arma-reforger",
            description="First",
            duration_seconds=1800.0,
        )

        video2 = Video(
            channel_id=channel.id,
            youtube_video_id="duplicate_123",
            title=Title("Video 2"),
            game="squad",
            description="Second",
            duration_seconds=1800.0,
        )

        await repo.save(video1)

        await repo.save(video2)

        retrieved = await repo.find_by_youtube_id("duplicate_123")
        assert retrieved is not None
        assert retrieved.title == video2.title


@pytest.mark.integration
class TestChannelRepositoryPostgres:
    """Integration tests for ChannelRepositoryImpl with PostgreSQL."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve_channel(self, db_session):
        """Test saving and retrieving a channel."""
        repo = ChannelRepositoryImpl(db_session)

        channel = Channel(
            youtube_channel_id="UCtest123",
            name="Test Gaming Channel",
            description="A gaming channel",
        )

        await repo.save(channel)

        retrieved = await repo.find_by_id(channel.id)
        assert retrieved is not None
        assert retrieved.name == "Test Gaming Channel"

    @pytest.mark.asyncio
    async def test_find_by_youtube_id(self, db_session):
        """Test finding channel by YouTube ID."""
        repo = ChannelRepositoryImpl(db_session)

        channel = Channel(
            youtube_channel_id="UCunique456",
            name="Unique Channel",
            description="Unique",
        )

        await repo.save(channel)

        found = await repo.find_by_youtube_id("UCunique456")
        assert found is not None
        assert found.id == channel.id

    @pytest.mark.asyncio
    async def test_channel_unique_constraint_youtube_id(self, db_session):
        """Test that YouTube channel ID must be unique."""
        repo = ChannelRepositoryImpl(db_session)

        channel1 = Channel(
            youtube_channel_id="UCdup789",
            name="Channel 1",
            description="First",
        )

        channel2 = Channel(
            youtube_channel_id="UCdup789",
            name="Channel 2",
            description="Second",
        )

        await repo.save(channel1)

        await repo.save(channel2)

        retrieved = await repo.find_by_youtube_id("UCdup789")
        assert retrieved is not None
        assert retrieved.name == "Channel 2"


@pytest.mark.integration
class TestPublicationRepositoryPostgres:
    """Integration tests for PublicationRepositoryImpl with PostgreSQL."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve_publication(self, db_session):
        """Test saving and retrieving a publication."""
        repo = PublicationRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCpub001",
            name="Publication Channel",
            description="Channel for publication tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="pub_video_001",
            title=Title("Publication Video"),
            game="arma-reforger",
            description="Publication test",
            duration_seconds=1800.0,
        )
        await VideoRepositoryImpl(db_session).save(video)

        publication = Publication(
            video_id=video.id.value,
            status=PublicationStatus.DRAFT,
        )

        await repo.save(publication)

        retrieved = await repo.find_by_id(publication.id)
        assert retrieved is not None
        assert retrieved.status == PublicationStatus.DRAFT

    @pytest.mark.asyncio
    async def test_find_by_video_id(self, db_session):
        """Test finding publication by video ID."""
        repo = PublicationRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCpub002",
            name="Publication Channel 2",
            description="Channel for publication tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="pub_video_002",
            title=Title("Publication Video 2"),
            game="arma-reforger",
            description="Publication test",
            duration_seconds=1800.0,
        )
        await VideoRepositoryImpl(db_session).save(video)

        publication = Publication(
            video_id=video.id.value,
            status=PublicationStatus.ANALYZED,
        )

        await repo.save(publication)

        found = await repo.find_by_video(video.id.value)
        assert found is not None
        assert found.id == publication.id

    @pytest.mark.asyncio
    async def test_publication_status_transitions(self, db_session):
        """Test publication status transitions."""
        repo = PublicationRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCpub003",
            name="Publication Channel 3",
            description="Channel for publication tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="pub_video_003",
            title=Title("Publication Video 3"),
            game="arma-reforger",
            description="Publication test",
            duration_seconds=1800.0,
        )
        await VideoRepositoryImpl(db_session).save(video)

        publication = Publication(
            video_id=video.id.value,
            status=PublicationStatus.DRAFT,
        )

        await repo.save(publication)

        publication.mark_ready_for_review()
        await repo.save(publication)

        retrieved = await repo.find_by_id(publication.id)
        assert retrieved.status == PublicationStatus.READY_FOR_REVIEW


@pytest.mark.integration
class TestSeoAnalysisRepositoryPostgres:
    """Integration tests for AnalysisRepositoryImpl with PostgreSQL."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve_seo_analysis(self, db_session):
        """Test saving and retrieving SEO analysis."""
        repo = AnalysisRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCseo001",
            name="SEO Channel",
            description="Channel for SEO tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="seo_video_001",
            title=Title("SEO Video"),
            game="arma-reforger",
            description="SEO test",
            duration_seconds=1800.0,
        )
        await VideoRepositoryImpl(db_session).save(video)

        seo = SeoAnalysis(
            video_id=video.id.value,
            title=Title("Optimized Title"),
            description="Optimized description",
            tags=Tags(["tag1", "tag2"]),
            keywords=["keyword1"],
            seo_score=SeoScore(80.0),
        )

        await repo.save_seo_analysis(seo)

        retrieved = await repo.find_seo_analysis_by_video(video.id.value)
        assert retrieved is not None
        assert retrieved.title.value == "Optimized Title"

    @pytest.mark.asyncio
    async def test_save_and_retrieve_edit_plan(self, db_session):
        """Test saving and retrieving edit plan."""
        repo = AnalysisRepositoryImpl(db_session)
        channel = Channel(
            youtube_channel_id="UCseo002",
            name="SEO Channel 2",
            description="Channel for SEO tests",
        )
        await ChannelRepositoryImpl(db_session).save(channel)

        video = Video(
            channel_id=channel.id,
            youtube_video_id="seo_video_002",
            title=Title("SEO Video 2"),
            game="arma-reforger",
            description="SEO test",
            duration_seconds=1800.0,
        )
        await VideoRepositoryImpl(db_session).save(video)

        plan = EditPlan(
            video_id=video.id.value,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(1000),
                    segment_type=SegmentType.KEEP,
                )
            ],
        )

        await repo.save_edit_plan(plan)

        retrieved = await repo.find_edit_plan_by_video(video.id.value)
        assert retrieved is not None
        assert retrieved.id == plan.id
