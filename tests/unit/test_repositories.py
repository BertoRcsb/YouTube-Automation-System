"""Unit tests for repository implementations."""

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.domain.entities.channel import Channel
from src.domain.entities.publication import Publication
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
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


@pytest.mark.asyncio
class TestChannelRepository:
    """Test suite for ChannelRepository implementation."""

    async def test_save_channel(self):
        """Test saving a channel to database."""
        # Arrange
        mock_session = AsyncMock()
        repo = ChannelRepositoryImpl(mock_session)

        channel = Channel(
            youtube_channel_id="UC_test123",
            name="Test Channel",
            description="Test Description",
        )

        # Act
        await repo.save(channel)

        # Assert
        assert mock_session.execute.called
        assert mock_session.flush.called

    async def test_find_channel_by_id(self):
        """Test finding a channel by ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_model = MagicMock()
        mock_model.id = uuid4()
        mock_model.youtube_channel_id = "UC_test123"
        mock_model.name = "Test Channel"
        mock_result.scalar_one_or_none.return_value = mock_model
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = ChannelRepositoryImpl(mock_session)
        channel_id = uuid4()

        # Act
        result = await repo.find_by_id(channel_id)

        # Assert
        assert mock_session.execute.called

    async def test_find_channel_by_youtube_id(self):
        """Test finding a channel by YouTube ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = ChannelRepositoryImpl(mock_session)

        # Act
        await repo.find_by_youtube_id("UC_test123")

        # Assert
        assert mock_session.execute.called


@pytest.mark.asyncio
class TestVideoRepository:
    """Test suite for VideoRepository implementation."""

    async def test_save_video(self):
        """Test saving a video to database."""
        # Arrange
        mock_session = AsyncMock()
        repo = VideoRepositoryImpl(mock_session)
        channel_id = uuid4()

        video = Video(
            channel_id=channel_id,
            youtube_video_id="yt_123",
            title=Title("Test Video"),
            description="Test Description",
        )

        # Act
        await repo.save(video)

        # Assert
        assert mock_session.execute.called
        assert mock_session.flush.called

    async def test_find_video_by_id(self):
        """Test finding a video by ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = VideoRepositoryImpl(mock_session)
        video_id = uuid4()

        # Act
        result = await repo.find_by_id(video_id)

        # Assert
        assert mock_session.execute.called

    async def test_find_video_by_youtube_id(self):
        """Test finding a video by YouTube ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = VideoRepositoryImpl(mock_session)

        # Act
        await repo.find_by_youtube_id("yt_123")

        # Assert
        assert mock_session.execute.called

    async def test_find_videos_by_channel(self):
        """Test finding all videos for a channel."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = VideoRepositoryImpl(mock_session)
        channel_id = uuid4()

        # Act
        result = await repo.find_by_channel(channel_id)

        # Assert
        assert isinstance(result, list)
        assert mock_session.execute.called

    async def test_delete_video(self):
        """Test deleting a video."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = VideoRepositoryImpl(mock_session)
        video_id = uuid4()

        # Act
        await repo.delete(video_id)

        # Assert
        assert mock_session.execute.called
        assert mock_session.flush.called


@pytest.mark.asyncio
class TestPublicationRepository:
    """Test suite for PublicationRepository implementation."""

    async def test_save_publication(self):
        """Test saving a publication to database."""
        # Arrange
        mock_session = AsyncMock()
        repo = PublicationRepositoryImpl(mock_session)

        video_id = uuid4()
        publication = Publication(
            video_id=video_id,
            status=PublicationStatus.DRAFT,
        )

        # Act
        await repo.save(publication)

        # Assert
        assert mock_session.execute.called
        assert mock_session.flush.called

    async def test_find_publication_by_video(self):
        """Test finding a publication by video ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = PublicationRepositoryImpl(mock_session)
        video_id = uuid4()

        # Act
        result = await repo.find_by_video(video_id)

        # Assert
        assert mock_session.execute.called


@pytest.mark.asyncio
class TestSeoAnalysisRepository:
    """Test suite for SeoAnalysis repository operations."""

    async def test_save_seo_analysis(self):
        """Test saving SEO analysis to database."""
        # Arrange
        mock_session = AsyncMock()
        repo = AnalysisRepositoryImpl(mock_session)

        video_id = uuid4()
        seo_analysis = SeoAnalysis(
            video_id=video_id,
            title=Title("Test SEO Title"),
            description="Test description",
            tags=Tags(["tag1", "tag2"]),
            keywords=["keyword1"],
            hashtags=["#tag1"],
            seo_score=SeoScore(8.5),
            recommendations=[],
        )

        # Act
        await repo.save_seo_analysis(seo_analysis)

        # Assert
        assert mock_session.add.called
        assert mock_session.flush.called

    async def test_find_seo_analysis_by_video(self):
        """Test finding SEO analysis by video ID."""
        # Arrange
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)

        repo = AnalysisRepositoryImpl(mock_session)
        video_id = uuid4()

        # Act
        result = await repo.find_seo_analysis_by_video(video_id)

        # Assert
        assert mock_session.execute.called

    async def test_save_edit_plan(self):
        """Test saving edit plan to database."""
        # Arrange
        mock_session = AsyncMock()
        repo = AnalysisRepositoryImpl(mock_session)

        # Create a mock edit plan
        edit_plan = MagicMock()
        edit_plan.video_id = uuid4()

        # Act
        await repo.save_edit_plan(edit_plan)

        # Assert
        assert mock_session.add.called
        assert mock_session.flush.called
