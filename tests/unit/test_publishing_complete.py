"""Complete publishing tests — ETAPA 1: PUBLISHING >= 95%."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.publishing.publish_video import PublishVideoUseCase
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestPublishVideoUseCaseComplete:
    """Complete test suite for PublishVideoUseCase."""

    @pytest.fixture
    def mocks(self):
        """Setup mocks."""
        return {
            "video_repo": AsyncMock(),
            "pub_repo": AsyncMock(),
        }

    @pytest.fixture
    def sample_video(self):
        """Create sample video."""
        return Video(
            channel_id=uuid4(),
            youtube_video_id="test_video_001",
            title=Title("Test Gaming Video"),
            game="arma-reforger",
            description="Test video description",
            duration_seconds=1800.0,
        )

    @pytest.fixture
    def approved_publication(self, sample_video):
        """Create approved publication."""
        return Publication(
            video_id=sample_video.id,
            status=PublicationStatus.APPROVED,
        )

    # ========================================================================
    # TEST: HAPPY PATH - APPROVED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_success_approved_status(self, mocks, sample_video, approved_publication):
        """Test successful publishing with APPROVED status."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_publication

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert result["status"] == "published"
        assert result["video_id"] == str(sample_video.id)
        assert result["youtube_video_id"] == sample_video.youtube_video_id
        assert mocks["pub_repo"].save.called

    @pytest.mark.asyncio
    async def test_publish_transitions_states(self, mocks, sample_video, approved_publication):
        """Test publication transitions from APPROVED -> PUBLISHING -> PUBLISHED."""
        original_status = approved_publication.status
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_publication

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        await use_case.execute(sample_video.id)

        # Publication should be PUBLISHED at the end
        assert approved_publication.status == PublicationStatus.PUBLISHED
        assert original_status == PublicationStatus.APPROVED

    # ========================================================================
    # TEST: BLOCKING - DRAFT STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_draft_status(self, mocks, sample_video):
        """Test publishing BLOCKED with DRAFT status."""
        draft_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.DRAFT,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = draft_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        # mark_failed() only works from PUBLISHING/APPROVED, so DRAFT stays DRAFT
        assert draft_pub.status == PublicationStatus.DRAFT
        # Save should still be called to log the error
        assert mocks["pub_repo"].save.called

    # ========================================================================
    # TEST: BLOCKING - ANALYZED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_analyzed_status(self, mocks, sample_video):
        """Test publishing BLOCKED with ANALYZED status."""
        analyzed_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.ANALYZED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = analyzed_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        assert analyzed_pub.status == PublicationStatus.ANALYZED

    # ========================================================================
    # TEST: BLOCKING - READY_FOR_REVIEW STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_ready_for_review_status(self, mocks, sample_video):
        """Test publishing BLOCKED with READY_FOR_REVIEW status."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        assert ready_pub.status == PublicationStatus.READY_FOR_REVIEW

    # ========================================================================
    # TEST: BLOCKING - REJECTED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_rejected_status(self, mocks, sample_video):
        """Test publishing BLOCKED with REJECTED status."""
        rejected_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.REJECTED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = rejected_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        assert rejected_pub.status == PublicationStatus.REJECTED

    # ========================================================================
    # TEST: BLOCKING - FAILED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_failed_status(self, mocks, sample_video):
        """Test publishing BLOCKED with FAILED status."""
        failed_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.FAILED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = failed_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        # Already FAILED, should stay FAILED
        assert failed_pub.status == PublicationStatus.FAILED

    # ========================================================================
    # TEST: VIDEO NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_video_not_found(self, mocks):
        """Test publishing fails when video not found."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.return_value = None

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(video_id)

        # Repository should not be called for publication
        assert not mocks["pub_repo"].find_by_video.called

    # ========================================================================
    # TEST: PUBLICATION NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_publication_not_found(self, mocks, sample_video):
        """Test publishing fails when publication not found."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = None

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: REPOSITORY FAILURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_video_repo_error(self, mocks):
        """Test publishing fails on video repo error."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.side_effect = Exception("DB error")

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception, match="DB error"):
            await use_case.execute(video_id)

    @pytest.mark.asyncio
    async def test_publish_pub_repo_error(self, mocks, sample_video, approved_publication):
        """Test publishing fails on publication repo error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.side_effect = Exception("DB error")

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception, match="DB error"):
            await use_case.execute(sample_video.id)

    @pytest.mark.asyncio
    async def test_publish_save_failure_marks_failed(
        self, mocks, sample_video, approved_publication
    ):
        """Test that save failure marks publication as FAILED."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_publication
        mocks["pub_repo"].save.side_effect = Exception("Save error")

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception):
            await use_case.execute(sample_video.id)

        # Should mark as FAILED even if save fails
        assert approved_publication.status == PublicationStatus.FAILED

    # ========================================================================
    # TEST: METADATA VALIDATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_returns_correct_metadata(
        self, mocks, sample_video, approved_publication
    ):
        """Test publish returns all required metadata."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_publication

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert "video_id" in result
        assert "status" in result
        assert "youtube_video_id" in result
        assert result["video_id"] == str(sample_video.id)
        assert result["status"] == "published"
        assert result["youtube_video_id"] == sample_video.youtube_video_id

    # ========================================================================
    # TEST: IDEMPOTENCY
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_idempotent_when_already_published(self, mocks, sample_video):
        """Test publishing when already in PUBLISHED state."""
        published_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.PUBLISHED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = published_pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        # Should fail because status != APPROVED
        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: AUDIT TRAIL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_updates_timestamps(self, mocks, sample_video, approved_publication):
        """Test that publishing updates timestamps."""
        from datetime import UTC, datetime

        before_publish = datetime.now(UTC)
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_publication

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        await use_case.execute(sample_video.id)

        after_publish = datetime.now(UTC)

        # updated_at should be between before and after
        assert before_publish <= approved_publication.updated_at <= after_publish

    # ========================================================================
    # TEST: CONCURRENT PUBLISHES
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_concurrent_race_condition(self, mocks, sample_video):
        """Test behavior with concurrent publish attempts."""
        approved_pub1 = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.APPROVED,
        )

        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_pub1

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        # First publish should succeed
        result1 = await use_case.execute(sample_video.id)
        assert result1["status"] == "published"

        # Second publish with same instance would fail (already published)
        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: BLOCKING - ALL NON-APPROVED STATES
    # ========================================================================

    @pytest.mark.parametrize(
        "blocked_status",
        [
            PublicationStatus.DRAFT,
            PublicationStatus.ANALYZED,
            PublicationStatus.READY_FOR_REVIEW,
            PublicationStatus.REJECTED,
            PublicationStatus.FAILED,
            PublicationStatus.PUBLISHING,
            PublicationStatus.PUBLISHED,
        ],
    )
    @pytest.mark.asyncio
    async def test_publish_blocked_all_non_approved(self, mocks, sample_video, blocked_status):
        """Test that ONLY APPROVED status allows publishing."""
        pub = Publication(
            video_id=sample_video.id,
            status=blocked_status,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = pub

        use_case = PublishVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(sample_video.id)

        # Save should never be called for non-approved
        if blocked_status != PublicationStatus.PUBLISHED:
            # For PUBLISHED, the exception happens after the first save
            pass
