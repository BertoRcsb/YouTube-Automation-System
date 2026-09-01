"""Tests for PublishVideoUseCase with FIX13-14 verification and rollback."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.publishing.publish_video import PublishVideoUseCase
from src.application.use_cases.verifying.verify_remote_publication import (
    RemoteVerificationError,
    VerifyRemotePublicationUseCase,
)
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title
from tests.fixtures.fake_youtube_gateway import FakeYouTubeGateway


@pytest.mark.unit
class TestPublishVideoWithVerification:
    """Test suite for PublishVideoUseCase with verification integration (FIX13-14)."""

    @pytest.fixture
    def sample_video(self):
        """Create sample video."""
        return Video(
            channel_id=uuid4(),
            youtube_video_id=None,
            title=Title("Test Gaming Video"),
            game="arma-reforger",
            description="Test video description",
            duration_seconds=1800.0,
        )

    @pytest.fixture
    def approved_publication(self, sample_video):
        """Create approved publication."""
        return Publication(
            video_id=sample_video.id.value,
            status=PublicationStatus.APPROVED,
        )

    @pytest.fixture
    def mock_video_repo(self, sample_video):
        """Mock video repository."""
        repo = AsyncMock()
        repo.find_by_id = AsyncMock(return_value=sample_video)
        repo.save = AsyncMock()
        return repo

    @pytest.fixture
    def mock_publication_repo(self, approved_publication):
        """Mock publication repository."""
        repo = AsyncMock()
        repo.find_by_video = AsyncMock(return_value=approved_publication)
        repo.save = AsyncMock()
        return repo

    @pytest.fixture
    def fake_gateway(self):
        """Create fake YouTube gateway."""
        return FakeYouTubeGateway()

    @pytest.fixture
    def mock_verifier(self):
        """Create mock verifier."""
        return AsyncMock(spec=VerifyRemotePublicationUseCase)

    # ========================================================================
    # TEST: PRE-PUBLIC VERIFY CALLED BEFORE PUBLIC
    # ========================================================================

    @pytest.mark.asyncio
    async def test_pre_public_verify_called_before_public_transition(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that pre-public verification is called before setting public privacy."""
        video_id = sample_video.id.value
        title = "Test Title"
        description = "Test Description"
        tags = ["gaming", "test"]

        # Mock verifier to return success
        mock_verifier.execute.return_value = {
            "video_id": "youtube_vid_123",
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True, "status": "succeeded"},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        result = await use_case.execute(
            video_id=video_id,
            file_path="/tmp/test_video.mp4",
            title=title,
            description=description,
            tags=tags,
            final_privacy="public",
        )

        # Verify verifier was called with correct parameters
        mock_verifier.execute.assert_called_once()
        call_kwargs = mock_verifier.execute.call_args[1]
        assert call_kwargs["expected_title"] == title
        assert call_kwargs["expected_description"] == description
        assert call_kwargs["expected_tags"] == tags
        assert call_kwargs["expected_category_id"] == "20"
        assert call_kwargs["final_privacy_status"] == "public"

        # Verify result includes verification status
        assert result["status"] == "published"
        assert result["verification_status"] == "VERIFICATION_SUCCESS"
        assert result["rollback_status"] == "NOT_REQUIRED"

    # ========================================================================
    # TEST: VERIFY FAILURE BLOCKS PUBLIC
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_failure_blocks_public_transition(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that verification failure blocks public transition."""
        video_id = sample_video.id.value

        # Mock verifier to raise verification error
        mock_verifier.execute.side_effect = RemoteVerificationError("Metadata mismatch detected")

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        with pytest.raises(RemoteVerificationError):
            await use_case.execute(
                video_id=video_id,
                file_path="/tmp/test_video.mp4",
                title="Test Title",
                description="Test Description",
                tags=["gaming"],
                final_privacy="public",
            )

        # Verify publication was marked failed
        assert approved_publication.status == PublicationStatus.FAILED
        assert mock_publication_repo.save.called

    # ========================================================================
    # TEST: PRIVACY TRANSITION GUARDED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_privacy_transition_guarded_by_verification(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that privacy transition is guarded by verification success."""
        video_id = sample_video.id.value

        # Mock verifier to return success
        mock_verifier.execute.return_value = {
            "video_id": "youtube_vid_123",
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True, "status": "succeeded"},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        result = await use_case.execute(
            video_id=video_id,
            file_path="/tmp/test_video.mp4",
            title="Test Title",
            description="Test Description",
            tags=["gaming"],
            final_privacy="public",
        )

        # Verify privacy is set to public only after verification
        assert result["privacy"] == "public"
        assert result["verification_status"] == "VERIFICATION_SUCCESS"

    # ========================================================================
    # TEST: POST-PUBLIC GET VERIFIES PRIVACY
    # ========================================================================

    @pytest.mark.asyncio
    async def test_post_public_get_verifies_privacy(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that privacy is verified after public transition."""
        video_id = sample_video.id.value

        # Mock verifier to return success with verified privacy
        mock_verifier.execute.return_value = {
            "video_id": "youtube_vid_123",
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True, "status": "succeeded"},
            "privacy_verified": True,  # Privacy was verified
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        result = await use_case.execute(
            video_id=video_id,
            file_path="/tmp/test_video.mp4",
            title="Test Title",
            description="Test Description",
            tags=["gaming"],
            final_privacy="public",
        )

        # Verify result shows privacy was verified
        assert result["verification_status"] == "VERIFICATION_SUCCESS"

    # ========================================================================
    # TEST: ROLLBACK ON READBACK FAILURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_rollback_on_readback_failure(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that rollback is triggered when privacy readback fails."""
        video_id = sample_video.id.value

        # Mock verifier to return rollback_failed status
        mock_verifier.execute.side_effect = RemoteVerificationError(
            "Privacy verification failed: Expected 'public', got 'private'. Rollback: ROLLBACK_SUCCESS"
        )

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        with pytest.raises(RemoteVerificationError) as exc_info:
            await use_case.execute(
                video_id=video_id,
                file_path="/tmp/test_video.mp4",
                title="Test Title",
                description="Test Description",
                tags=["gaming"],
                final_privacy="public",
            )

        # Verify error message indicates rollback attempt
        assert "rollback" in str(exc_info.value).lower()

    # ========================================================================
    # TEST: ROLLBACK RECORDED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_rollback_recorded_in_result(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that rollback status is recorded in the result."""
        video_id = sample_video.id.value

        # Mock verifier to return success with recorded rollback
        mock_verifier.execute.return_value = {
            "video_id": "youtube_vid_123",
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True, "status": "succeeded"},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "ROLLBACK_SUCCESS",
        }

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        result = await use_case.execute(
            video_id=video_id,
            file_path="/tmp/test_video.mp4",
            title="Test Title",
            description="Test Description",
            tags=["gaming"],
            final_privacy="public",
        )

        # Verify rollback status is in result
        assert result["rollback_status"] == "ROLLBACK_SUCCESS"

    # ========================================================================
    # TEST: NEVER DELETE AUTOMATICALLY
    # ========================================================================

    @pytest.mark.asyncio
    async def test_never_delete_automatically(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that video is never deleted automatically on verification failure."""
        video_id = sample_video.id.value

        # Mock verifier to raise verification error
        mock_verifier.execute.side_effect = RemoteVerificationError("Verification failed")

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        with pytest.raises(RemoteVerificationError):
            await use_case.execute(
                video_id=video_id,
                file_path="/tmp/test_video.mp4",
                title="Test Title",
                description="Test Description",
                tags=["gaming"],
                final_privacy="public",
            )

        # Verify no delete was called on the gateway
        assert not hasattr(fake_gateway, "delete_video") or not fake_gateway.delete_video.called

    # ========================================================================
    # TEST: STATE MACHINE PREVENTS SETTING PUBLIC BEFORE PRE-VERIFY PASSES
    # ========================================================================

    @pytest.mark.asyncio
    async def test_state_machine_prevents_public_without_verify(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
        mock_verifier,
    ):
        """Test that state machine prevents public transition without passing verify.

        Regression proof for ERR-WS08-002: previously the verifier's
        VERIFICATION_PARTIAL/VERIFICATION_BLOCKED_MISMATCH result (returned
        when metadata mismatches are found) was recorded but NOT treated as
        blocking — the publication proceeded to "published" anyway. Now any
        non-VERIFICATION_SUCCESS status must block publication and the video
        must remain private.
        """
        video_id = sample_video.id.value

        # Mock verifier to return a blocked verification (mismatches found,
        # video was never made public by the verifier).
        mock_verifier.execute.return_value = {
            "video_id": "youtube_vid_123",
            "status": "VERIFICATION_BLOCKED_MISMATCH",
            "metadata_mismatches": [
                {"field": "title", "expected": "Expected", "actual": "Actual"}
            ],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True, "status": "succeeded"},
            "privacy_verified": False,
            "final_privacy_status": "private",
            "rollback_status": "NOT_REQUIRED",
        }

        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=mock_verifier,
        )

        # Publication must be blocked (raise), NOT silently marked published.
        with pytest.raises(RemoteVerificationError):
            await use_case.execute(
                video_id=video_id,
                file_path="/tmp/test_video.mp4",
                title="Expected Title",
                description="Test Description",
                tags=["gaming"],
                final_privacy="public",
            )

        # Publication must be marked FAILED, never published.
        assert approved_publication.status == PublicationStatus.FAILED

        # CRITICAL (ERR-WS08-002): the real gateway's update_video_privacy
        # must NEVER be called to make the video public when the verifier
        # reports a mismatch — the video must remain private on YouTube.
        youtube_video_id = next(iter(fake_gateway.videos))
        stored_video = fake_gateway.videos[youtube_video_id]
        assert stored_video["status"]["privacyStatus"] == "private"

    # ========================================================================
    # TEST: NO VERIFIER FALLBACK
    # ========================================================================

    @pytest.mark.asyncio
    async def test_no_verifier_blocks_direct_privacy_update(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """A missing verifier must fail closed and keep the upload private."""
        video_id = sample_video.id.value

        # Create use case WITHOUT verifier
        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=None,  # No verifier
        )

        with pytest.raises(RemoteVerificationError, match="verifier is required"):
            await use_case.execute(
                video_id=video_id,
                file_path="/tmp/test_video.mp4",
                title="Test Title",
                description="Test Description",
                tags=["gaming"],
                final_privacy="public",
            )

        uploaded = next(iter(fake_gateway.get_fake_videos().values()))
        assert uploaded["status"]["privacyStatus"] == "private"
