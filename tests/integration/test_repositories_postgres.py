"""Integration tests for repositories against real PostgreSQL."""

from uuid import uuid4

import pytest

from src.domain.entities.channel import Channel
from src.domain.entities.edit_plan import EditPlan
from src.domain.entities.publication import Publication
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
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
        channel_id = uuid4()

        video = Video(
            channel_id=channel_id,
            youtube_video_id="test_video_001",
            title=Title("Test Video"),
            game="arma-reforger",
            description="A test video",
            duration_seconds=1800.0,
        )

        await repo.save(video)

        retrieved = await repo.find_by_id(video.id)
        assert retrieved is not None
        assert retrieved.youtube_video_id == "test_video_001"
        assert retrieved.title == video.title

    @pytest.mark.asyncio
    async def test_find_by_youtube_id(self, db_session):
        """Test finding video by YouTube ID."""
        repo = VideoRepositoryImpl(db_session)
        channel_id = uuid4()

        video = Video(
            channel_id=channel_id,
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
        channel_id = uuid4()

        video1 = Video(
            channel_id=channel_id,
            youtube_video_id="duplicate_123",
            title=Title("Video 1"),
            game="arma-reforger",
            description="First",
            duration_seconds=1800.0,
        )

        video2 = Video(
            channel_id=channel_id,
            youtube_video_id="duplicate_123",
            title=Title("Video 2"),
            game="squad",
            description="Second",
            duration_seconds=1800.0,
        )

        await repo.save(video1)

        with pytest.raises(Exception):
            await repo.save(video2)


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

        with pytest.raises(Exception):
            await repo.save(channel2)


@pytest.mark.integration
class TestPublicationRepositoryPostgres:
    """Integration tests for PublicationRepositoryImpl with PostgreSQL."""

    @pytest.mark.asyncio
    async def test_save_and_retrieve_publication(self, db_session):
        """Test saving and retrieving a publication."""
        repo = PublicationRepositoryImpl(db_session)
        video_id = uuid4()

        publication = Publication(
            video_id=video_id,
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
        video_id = uuid4()

        publication = Publication(
            video_id=video_id,
            status=PublicationStatus.ANALYZED,
        )

        await repo.save(publication)

        found = await repo.find_by_video(video_id)
        assert found is not None
        assert found.id == publication.id

    @pytest.mark.asyncio
    async def test_publication_status_transitions(self, db_session):
        """Test publication status transitions."""
        repo = PublicationRepositoryImpl(db_session)
        video_id = uuid4()

        publication = Publication(
            video_id=video_id,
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
        video_id = uuid4()

        seo = SeoAnalysis(
            video_id=video_id,
            title_candidate="Optimized Title",
            description="Optimized description",
            tags=["tag1", "tag2"],
        )

        await repo.save_seo_analysis(seo)

        retrieved = await repo.find_seo_analysis_by_video(video_id)
        assert retrieved is not None
        assert retrieved.title_candidate == "Optimized Title"

    @pytest.mark.asyncio
    async def test_save_and_retrieve_edit_plan(self, db_session):
        """Test saving and retrieving edit plan."""
        repo = AnalysisRepositoryImpl(db_session)
        video_id = uuid4()

        plan = EditPlan(
            video_id=video_id,
            scenes=[],
            suggested_cuts=[],
            pacing_score=8.5,
        )

        await repo.save_edit_plan(plan)

        retrieved = await repo.find_edit_plan_by_video(video_id)
        assert retrieved is not None
        assert retrieved.pacing_score == 8.5
