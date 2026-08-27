"""Improved unit tests for use cases with proper mocking."""

import contextlib
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.publishing.approve_video import ApproveVideoUseCase
from src.application.use_cases.seo.generate_seo import GenerateSeoUseCase, VideoNotFoundError
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestApproveVideoUseCaseImproved:
    """Unit tests for ApproveVideoUseCase with mocks."""

    @pytest.mark.asyncio
    async def test_approve_transitions_status(self):
        """Test approve transitions publication to approved status."""
        mock_video_repo = AsyncMock()
        mock_pub_repo = AsyncMock()

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="vid_123",
            title=Title("Test Video"),
            game="arma-reforger",
            description="Test",
            duration_seconds=1800.0,
        )

        publication = Publication(
            video_id=video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )

        mock_video_repo.find_by_id.return_value = video
        mock_pub_repo.find_by_video.return_value = publication

        use_case = ApproveVideoUseCase(mock_video_repo, mock_pub_repo)
        result = await use_case.execute(video.id)

        assert result["status"] == PublicationStatus.APPROVED.value
        assert mock_pub_repo.save.called

    @pytest.mark.asyncio
    async def test_approve_missing_video(self):
        """Test approval fails when video missing."""
        mock_video_repo = AsyncMock()
        mock_pub_repo = AsyncMock()
        mock_video_repo.find_by_id.return_value = None

        use_case = ApproveVideoUseCase(mock_video_repo, mock_pub_repo)

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(uuid4())

    @pytest.mark.asyncio
    async def test_approve_missing_publication(self):
        """Test approval fails when publication missing."""
        mock_video_repo = AsyncMock()
        mock_pub_repo = AsyncMock()

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="vid_456",
            title=Title("Test Gaming Video"),
            game="squad",
            description="Test",
            duration_seconds=1800.0,
        )

        mock_video_repo.find_by_id.return_value = video
        mock_pub_repo.find_by_video.return_value = None

        use_case = ApproveVideoUseCase(mock_video_repo, mock_pub_repo)

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(video.id)

    @pytest.mark.asyncio
    async def test_approve_calls_save(self):
        """Test approve saves publication to repository."""
        mock_video_repo = AsyncMock()
        mock_pub_repo = AsyncMock()

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="vid_789",
            title=Title("Video"),
            game="arma-reforger",
            description="Test",
            duration_seconds=1800.0,
        )

        publication = Publication(
            video_id=video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )

        mock_video_repo.find_by_id.return_value = video
        mock_pub_repo.find_by_video.return_value = publication

        use_case = ApproveVideoUseCase(mock_video_repo, mock_pub_repo)
        await use_case.execute(video.id)

        assert mock_pub_repo.save.called


@pytest.mark.unit
class TestGenerateSeoUseCaseImproved:
    """Unit tests for GenerateSeoUseCase - focus on interface, not internals."""

    @pytest.mark.asyncio
    async def test_generate_seo_missing_video(self):
        """Test SEO generation fails without video."""
        mock_video_repo = AsyncMock()
        mock_analysis_repo = AsyncMock()
        mock_seo_provider = AsyncMock()

        mock_video_repo.find_by_id.return_value = None

        use_case = GenerateSeoUseCase(
            mock_video_repo,
            mock_analysis_repo,
            mock_seo_provider,
        )

        with pytest.raises(VideoNotFoundError):
            await use_case.execute(uuid4())

    @pytest.mark.asyncio
    async def test_generate_seo_video_repo_called(self):
        """Test SEO generation calls video repository."""
        mock_video_repo = AsyncMock()
        mock_analysis_repo = AsyncMock()
        mock_seo_provider = AsyncMock()

        mock_video_repo.find_by_id.return_value = None

        use_case = GenerateSeoUseCase(
            mock_video_repo,
            mock_analysis_repo,
            mock_seo_provider,
        )

        video_id = uuid4()
        with contextlib.suppress(Exception):
            await use_case.execute(video_id)

        mock_video_repo.find_by_id.assert_called_once_with(video_id)

    @pytest.mark.asyncio
    async def test_generate_seo_repository_interaction(self):
        """Test SEO generation interacts with repositories."""
        mock_video_repo = AsyncMock()
        mock_analysis_repo = AsyncMock()
        mock_seo_provider = AsyncMock()

        video = Video(
            channel_id=uuid4(),
            youtube_video_id="vid_seo_repo",
            title=Title("Gaming Video Title"),
            game="arma-reforger",
            description="Test description content",
            duration_seconds=1800.0,
        )

        mock_video_repo.find_by_id.return_value = video
        mock_analysis_repo.find_edit_plan_by_video.return_value = None

        use_case = GenerateSeoUseCase(
            mock_video_repo,
            mock_analysis_repo,
            mock_seo_provider,
        )

        # Just test that repositories are called
        with contextlib.suppress(Exception):
            await use_case.execute(video.id)

        assert mock_video_repo.find_by_id.called
        assert mock_analysis_repo.find_edit_plan_by_video.called
