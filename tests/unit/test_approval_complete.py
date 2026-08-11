"""Complete approval tests — ETAPA 2: APPROVAL >= 95%."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.publishing.approve_video import ApproveVideoUseCase
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestApproveVideoUseCaseComplete:
    """Complete test suite for ApproveVideoUseCase."""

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
            youtube_video_id="test_approve_001",
            title=Title("Test Approval Video"),
            game="arma-reforger",
            description="Test video for approval",
            duration_seconds=1800.0,
        )

    # ========================================================================
    # TEST: HAPPY PATH - READY_FOR_REVIEW -> APPROVED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_success_from_ready_for_review(self, mocks, sample_video):
        """Test successful approval from READY_FOR_REVIEW status."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert result["status"] == PublicationStatus.APPROVED.value
        assert result["video_id"] == str(sample_video.id)
        assert ready_pub.status == PublicationStatus.APPROVED
        assert mocks["pub_repo"].save.called

    # ========================================================================
    # TEST: IDEMPOTENCY - ALREADY APPROVED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_already_approved(self, mocks, sample_video):
        """Test approval when already APPROVED."""
        approved_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.APPROVED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = approved_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        # Should still return success (idempotent)
        assert result["status"] == PublicationStatus.APPROVED.value
        # Status doesn't change (already approved)
        assert approved_pub.status == PublicationStatus.APPROVED

    # ========================================================================
    # TEST: BLOCKING - DRAFT STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_blocked_from_draft(self, mocks, sample_video):
        """Test approval BLOCKED from DRAFT status."""
        draft_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.DRAFT,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = draft_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        # approve() only works from READY_FOR_REVIEW, so stays DRAFT
        assert draft_pub.status == PublicationStatus.DRAFT
        # Result should not show APPROVED
        assert result["status"] != PublicationStatus.APPROVED.value

    # ========================================================================
    # TEST: BLOCKING - ANALYZED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_blocked_from_analyzed(self, mocks, sample_video):
        """Test approval BLOCKED from ANALYZED status."""
        analyzed_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.ANALYZED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = analyzed_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert analyzed_pub.status == PublicationStatus.ANALYZED
        assert result["status"] != PublicationStatus.APPROVED.value

    # ========================================================================
    # TEST: BLOCKING - REJECTED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_blocked_from_rejected(self, mocks, sample_video):
        """Test approval BLOCKED from REJECTED status."""
        rejected_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.REJECTED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = rejected_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert rejected_pub.status == PublicationStatus.REJECTED

    # ========================================================================
    # TEST: BLOCKING - FAILED STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_blocked_from_failed(self, mocks, sample_video):
        """Test approval BLOCKED from FAILED status."""
        failed_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.FAILED,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = failed_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert failed_pub.status == PublicationStatus.FAILED

    # ========================================================================
    # TEST: VIDEO NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_video_not_found(self, mocks):
        """Test approval fails when video not found."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.return_value = None

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(video_id)

    # ========================================================================
    # TEST: PUBLICATION NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_publication_not_found(self, mocks, sample_video):
        """Test approval fails when publication not found."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = None

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(ValueError, match="not found"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: REPOSITORY ERRORS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_video_repo_error(self, mocks):
        """Test approval fails on video repo error."""
        video_id = uuid4()
        mocks["video_repo"].find_by_id.side_effect = Exception("DB error")

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception, match="DB error"):
            await use_case.execute(video_id)

    @pytest.mark.asyncio
    async def test_approve_pub_repo_find_error(self, mocks, sample_video):
        """Test approval fails on publication repo find error."""
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.side_effect = Exception("DB error")

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception, match="DB error"):
            await use_case.execute(sample_video.id)

    @pytest.mark.asyncio
    async def test_approve_pub_repo_save_error(self, mocks, sample_video):
        """Test approval failure on save error."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub
        mocks["pub_repo"].save.side_effect = Exception("Save error")

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        with pytest.raises(Exception, match="Save error"):
            await use_case.execute(sample_video.id)

    # ========================================================================
    # TEST: TIMESTAMP UPDATES
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_updates_timestamp(self, mocks, sample_video):
        """Test that approval updates the timestamp."""
        from datetime import UTC, datetime

        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        before_approve = datetime.now(UTC)
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        await use_case.execute(sample_video.id)

        after_approve = datetime.now(UTC)

        assert before_approve <= ready_pub.updated_at <= after_approve

    # ========================================================================
    # TEST: CAN_PUBLISH AFTER APPROVAL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_enables_publishing(self, mocks, sample_video):
        """Test that after approval, publication can be published."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        assert not ready_pub.can_publish()

        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        await use_case.execute(sample_video.id)

        # After approval, should be publishable
        assert ready_pub.can_publish()

    # ========================================================================
    # TEST: RETURN VALUE STRUCTURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_return_structure(self, mocks, sample_video):
        """Test that approval returns proper structure."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])
        result = await use_case.execute(sample_video.id)

        assert "status" in result
        assert "video_id" in result
        assert result["video_id"] == str(sample_video.id)
        assert result["status"] == PublicationStatus.APPROVED.value

    # ========================================================================
    # TEST: MULTIPLE APPROVALS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_approve_multiple_times_idempotent(self, mocks, sample_video):
        """Test that approving multiple times is safe (idempotent)."""
        ready_pub = Publication(
            video_id=sample_video.id,
            status=PublicationStatus.READY_FOR_REVIEW,
        )
        mocks["video_repo"].find_by_id.return_value = sample_video
        mocks["pub_repo"].find_by_video.return_value = ready_pub

        use_case = ApproveVideoUseCase(mocks["video_repo"], mocks["pub_repo"])

        # First approval
        result1 = await use_case.execute(sample_video.id)
        assert result1["status"] == PublicationStatus.APPROVED.value

        # Second approval (already approved)
        result2 = await use_case.execute(sample_video.id)
        assert result2["status"] == PublicationStatus.APPROVED.value

        # Still approved
        assert ready_pub.status == PublicationStatus.APPROVED
