"""Comprehensive tests for application use cases."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from src.application.use_cases.seo.generate_seo import GenerateSeoUseCase, VideoNotFoundError
from src.application.use_cases.publishing.approve_video import ApproveVideoUseCase
from src.application.use_cases.analytics.collect_analytics import CollectAnalyticsUseCase
from src.application.use_cases.shorts.identify_shorts import IdentifyShortsUseCase
from src.domain.entities.video import Video
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.entities.publication import Publication
from src.domain.entities.analytics import Analytics
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.enums.video_status import VideoStatus
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.timestamp import Timestamp


# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture
def sample_video():
    """Create a sample video."""
    return Video(
        channel_id=uuid4(),
        youtube_video_id="test_123",
        title=Title("Test Video Title"),
        game="arma-reforger",
        description="Test description",
        duration_seconds=3600.0,
    )


@pytest.fixture
def sample_publication():
    """Create a sample publication."""
    return Publication(
        video_id=uuid4(),
        status=PublicationStatus.READY_FOR_REVIEW,
    )


@pytest.fixture
def mock_video_repo():
    """Mock video repository."""
    repo = AsyncMock()
    repo.find_by_id = AsyncMock()
    repo.save = AsyncMock()
    return repo


@pytest.fixture
def mock_analysis_repo():
    """Mock analysis repository."""
    repo = AsyncMock()
    repo.find_edit_plan_by_video = AsyncMock(return_value=None)
    repo.save_seo_analysis = AsyncMock()
    return repo


@pytest.fixture
def mock_publication_repo():
    """Mock publication repository."""
    repo = AsyncMock()
    repo.find_by_video = AsyncMock()
    repo.save = AsyncMock()
    return repo


@pytest.fixture
def mock_seo_provider():
    """Mock SEO provider."""
    provider = AsyncMock()
    provider.generate_seo = AsyncMock(
        return_value=MagicMock(
            title_candidates=["Title 1", "Title 2"],
            description="Generated description",
            tags=["tag1", "tag2", "tag3"],
            hashtags=["#tag1"],
            keywords=["keyword1", "keyword2"],
            seo_score=75.0,
            recommendations=["Use more keywords"],
        )
    )
    return provider


# ============================================================================
# TEST: GenerateSeoUseCase
# ============================================================================


class TestGenerateSeoUseCase:
    """Tests for GenerateSeoUseCase."""

    @pytest.mark.asyncio
    async def test_generate_seo_success(self, sample_video, mock_video_repo, mock_analysis_repo, mock_seo_provider):
        """Test successful SEO generation."""
        mock_video_repo.find_by_id.return_value = sample_video
        use_case = GenerateSeoUseCase(mock_video_repo, mock_analysis_repo, mock_seo_provider)

        result = await use_case.execute(sample_video.id.value)

        assert result["status"] == "success"
        assert result["video_id"] == str(sample_video.id.value)
        assert mock_video_repo.find_by_id.called
        assert mock_seo_provider.generate_seo.called

    @pytest.mark.asyncio
    async def test_generate_seo_video_not_found(self, mock_video_repo, mock_analysis_repo, mock_seo_provider):
        """Test SEO generation fails when video not found."""
        video_id = uuid4()
        mock_video_repo.find_by_id.return_value = None
        use_case = GenerateSeoUseCase(mock_video_repo, mock_analysis_repo, mock_seo_provider)

        with pytest.raises(VideoNotFoundError):
            await use_case.execute(video_id)

    @pytest.mark.asyncio
    async def test_generate_seo_provider_error(self, sample_video, mock_video_repo, mock_analysis_repo, mock_seo_provider):
        """Test SEO generation fails when provider errors."""
        mock_video_repo.find_by_id.return_value = sample_video
        mock_seo_provider.generate_seo.side_effect = Exception("Provider error")
        use_case = GenerateSeoUseCase(mock_video_repo, mock_analysis_repo, mock_seo_provider)

        with pytest.raises(Exception):
            await use_case.execute(sample_video.id.value)

    @pytest.mark.asyncio
    async def test_generate_seo_persists_analysis(self, sample_video, mock_video_repo, mock_analysis_repo, mock_seo_provider):
        """Test that SEO analysis is persisted."""
        mock_video_repo.find_by_id.return_value = sample_video
        use_case = GenerateSeoUseCase(mock_video_repo, mock_analysis_repo, mock_seo_provider)

        await use_case.execute(sample_video.id.value)

        # Should save the analysis
        assert mock_analysis_repo.save_seo_analysis.called


# ============================================================================
# TEST: ApproveVideoUseCase
# ============================================================================


class TestApproveVideoUseCase:
    """Tests for ApproveVideoUseCase."""

    @pytest.mark.asyncio
    async def test_approve_video_success(self, sample_video, sample_publication, mock_video_repo, mock_publication_repo):
        """Test successful video approval."""
        mock_video_repo.find_by_id.return_value = sample_video
        mock_publication_repo.find_by_video.return_value = sample_publication

        use_case = ApproveVideoUseCase(mock_video_repo, mock_publication_repo)
        result = await use_case.execute(sample_video.id.value)

        assert result["status"] == PublicationStatus.APPROVED.value
        assert result["video_id"] == str(sample_video.id.value)
        assert mock_publication_repo.save.called

    @pytest.mark.asyncio
    async def test_approve_video_not_found(self, mock_video_repo, mock_publication_repo):
        """Test approval fails when video not found."""
        video_id = uuid4()
        mock_video_repo.find_by_id.return_value = None
        use_case = ApproveVideoUseCase(mock_video_repo, mock_publication_repo)

        with pytest.raises(ValueError, match="Video .* not found"):
            await use_case.execute(video_id)

    @pytest.mark.asyncio
    async def test_approve_video_publication_not_found(self, sample_video, mock_video_repo, mock_publication_repo):
        """Test approval fails when publication not found."""
        mock_video_repo.find_by_id.return_value = sample_video
        mock_publication_repo.find_by_video.return_value = None
        use_case = ApproveVideoUseCase(mock_video_repo, mock_publication_repo)

        with pytest.raises(ValueError, match="Publication .* not found"):
            await use_case.execute(sample_video.id.value)

    @pytest.mark.asyncio
    async def test_approve_video_changes_status(self, sample_video, mock_video_repo, mock_publication_repo):
        """Test that approval changes publication status."""
        mock_video_repo.find_by_id.return_value = sample_video
        pub = Publication(video_id=sample_video.id.value, status=PublicationStatus.READY_FOR_REVIEW)
        original_status = pub.status
        mock_publication_repo.find_by_video.return_value = pub

        use_case = ApproveVideoUseCase(mock_video_repo, mock_publication_repo)
        await use_case.execute(sample_video.id.value)

        # Status should have changed
        assert pub.status != original_status
        assert pub.status == PublicationStatus.APPROVED


# ============================================================================
# TEST: CollectAnalyticsUseCase
# ============================================================================


class TestCollectAnalyticsUseCase:
    """Tests for CollectAnalyticsUseCase."""

    @pytest.mark.asyncio
    async def test_collect_analytics_success(self, sample_video, mock_video_repo):
        """Test successful analytics collection."""
        mock_video_repo.find_by_id.return_value = sample_video
        use_case = CollectAnalyticsUseCase(mock_video_repo)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            views=1000,
            likes=100,
            comments=50,
            shares=10,
            watch_time_hours=500.0,
            avg_view_duration_seconds=180.0,
            ctr=0.05,
        )

        assert result["video_id"] == str(sample_video.id.value)
        assert result["views"] == 1000
        assert result["likes"] == 100
        assert result["comments"] == 50
        assert "engagement_rate" in result

    @pytest.mark.asyncio
    async def test_collect_analytics_video_not_found(self, mock_video_repo):
        """Test analytics collection fails when video not found."""
        video_id = uuid4()
        mock_video_repo.find_by_id.return_value = None
        use_case = CollectAnalyticsUseCase(mock_video_repo)

        with pytest.raises(ValueError, match="Video .* not found"):
            await use_case.execute(
                video_id=video_id,
                views=100,
                likes=10,
                comments=5,
                shares=1,
                watch_time_hours=50.0,
                avg_view_duration_seconds=180.0,
                ctr=0.01,
            )

    @pytest.mark.asyncio
    async def test_collect_analytics_calculates_engagement_rate(self, sample_video, mock_video_repo):
        """Test that engagement rate is calculated."""
        mock_video_repo.find_by_id.return_value = sample_video
        use_case = CollectAnalyticsUseCase(mock_video_repo)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            views=1000,
            likes=100,
            comments=50,
            shares=10,
            watch_time_hours=500.0,
            avg_view_duration_seconds=180.0,
            ctr=0.05,
        )

        # Engagement rate should be present and calculable
        assert "engagement_rate" in result
        assert isinstance(result["engagement_rate"], (int, float))


# ============================================================================
# TEST: IdentifyShortsUseCase
# ============================================================================


class TestIdentifyShortsUseCase:
    """Tests for IdentifyShortsUseCase."""

    @pytest.mark.asyncio
    async def test_identify_shorts_with_candidates(self, mock_video_repo, mock_analysis_repo):
        """Test shorts identification with candidates."""
        video_id = uuid4()

        # Create edit plan with SHORT_CANDIDATE segments
        edit_plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(10000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(10000),
                    end=Timestamp(60000),
                    segment_type=SegmentType.SHORT_CANDIDATE,
                    reason="funny moment",
                ),
                EditSegment(
                    start=Timestamp(60000),
                    end=Timestamp(120000),
                    segment_type=SegmentType.KEEP,
                ),
            ],
        )

        mock_analysis_repo.find_edit_plan_by_video.return_value = edit_plan
        use_case = IdentifyShortsUseCase(mock_video_repo, mock_analysis_repo)

        result = await use_case.execute(video_id)

        assert result["video_id"] == str(video_id)
        assert result["shorts_count"] == 1
        assert len(result["candidates"]) == 1
        assert result["candidates"][0]["start_ms"] == 10000
        assert result["candidates"][0]["end_ms"] == 60000

    @pytest.mark.asyncio
    async def test_identify_shorts_no_edit_plan(self, mock_video_repo, mock_analysis_repo):
        """Test shorts identification when no edit plan exists."""
        video_id = uuid4()
        mock_analysis_repo.find_edit_plan_by_video.return_value = None
        use_case = IdentifyShortsUseCase(mock_video_repo, mock_analysis_repo)

        result = await use_case.execute(video_id)

        assert result["shorts_candidates"] == []

    @pytest.mark.asyncio
    async def test_identify_shorts_no_candidates(self, mock_video_repo, mock_analysis_repo):
        """Test shorts identification with no SHORT_CANDIDATE segments."""
        video_id = uuid4()

        # Create edit plan without SHORT_CANDIDATE segments
        edit_plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(120000),
                    segment_type=SegmentType.KEEP,
                ),
            ],
        )

        mock_analysis_repo.find_edit_plan_by_video.return_value = edit_plan
        use_case = IdentifyShortsUseCase(mock_video_repo, mock_analysis_repo)

        result = await use_case.execute(video_id)

        assert result["shorts_count"] == 0
        assert len(result["candidates"]) == 0

    @pytest.mark.asyncio
    async def test_identify_shorts_multiple_candidates(self, mock_video_repo, mock_analysis_repo):
        """Test shorts identification with multiple candidates."""
        video_id = uuid4()

        # Create edit plan with multiple SHORT_CANDIDATE segments
        edit_plan = EditPlan(
            video_id=video_id,
            segments=[
                EditSegment(
                    start=Timestamp(0),
                    end=Timestamp(30000),
                    segment_type=SegmentType.SHORT_CANDIDATE,
                    reason="moment 1",
                ),
                EditSegment(
                    start=Timestamp(30000),
                    end=Timestamp(60000),
                    segment_type=SegmentType.KEEP,
                ),
                EditSegment(
                    start=Timestamp(60000),
                    end=Timestamp(90000),
                    segment_type=SegmentType.SHORT_CANDIDATE,
                    reason="moment 2",
                ),
            ],
        )

        mock_analysis_repo.find_edit_plan_by_video.return_value = edit_plan
        use_case = IdentifyShortsUseCase(mock_video_repo, mock_analysis_repo)

        result = await use_case.execute(video_id)

        assert result["shorts_count"] == 2
        assert len(result["candidates"]) == 2


# ============================================================================
# TEST: Additional Use Case Stubs (expandable)
# ============================================================================


class TestPublishVideoUseCase:
    """Tests for PublishVideoUseCase (stub)."""

    @pytest.mark.asyncio
    async def test_publish_video_requires_implementation(self):
        """Placeholder for PublishVideoUseCase tests."""
        # Will be expanded in next iteration
        pass


class TestSyncChannelUseCase:
    """Tests for SyncChannelUseCase (stub)."""

    @pytest.mark.asyncio
    async def test_sync_channel_requires_implementation(self):
        """Placeholder for SyncChannelUseCase tests."""
        # Will be expanded in next iteration
        pass


class TestGenerateThumbnailsUseCase:
    """Tests for GenerateThumbnailsUseCase (stub)."""

    @pytest.mark.asyncio
    async def test_generate_thumbnails_requires_implementation(self):
        """Placeholder for GenerateThumbnailsUseCase tests."""
        # Will be expanded in next iteration
        pass
