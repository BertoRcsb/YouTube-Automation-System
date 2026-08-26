"""Tests for VerificationService — state tracking and retry logic."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from src.application.services.verification_service import (
    VerificationAudit,
    VerificationResult,
    VerificationService,
    VerificationStatus,
)
from src.application.use_cases.verifying.verify_remote_publication import (
    RemoteVerificationError,
    VerifyRemotePublicationUseCase,
)


@pytest.mark.unit
class TestVerificationService:
    """Test suite for verification service."""

    @pytest.fixture
    def verify_use_case_mock(self):
        """Create mock verification use case."""
        return AsyncMock(spec=VerifyRemotePublicationUseCase)

    @pytest.fixture
    def service(self, verify_use_case_mock):
        """Create verification service."""
        return VerificationService(verify_use_case_mock, max_retries=3)

    # ========================================================================
    # TEST: HAPPY PATH - SUCCESSFUL VERIFICATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_success_on_first_attempt(self, service, verify_use_case_mock):
        """Test successful verification on first attempt."""
        video_id = "test_video_001"
        expected_title = "Test Title"
        expected_description = "Test Description"
        expected_tags = ["gaming", "test"]
        expected_category_id = "20"

        verify_use_case_mock.execute.return_value = {
            "video_id": video_id,
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title=expected_title,
            expected_description=expected_description,
            expected_tags=expected_tags,
            expected_category_id=expected_category_id,
            final_privacy_status="public",
        )

        assert result.video_id == video_id
        assert result.status == VerificationStatus.SUCCESS
        assert len(result.audits) == 1
        assert result.audits[0].status == VerificationStatus.SUCCESS
        assert result.audits[0].privacy_verified is True
        assert result.last_verification_at is not None

    # ========================================================================
    # TEST: PARTIAL VERIFICATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_partial_with_mismatches(self, service, verify_use_case_mock):
        """Test verification with metadata mismatches."""
        video_id = "test_video_002"

        verify_use_case_mock.execute.return_value = {
            "video_id": video_id,
            "status": "VERIFICATION_PARTIAL",
            "metadata_mismatches": [
                {
                    "field": "title",
                    "expected": "Expected",
                    "actual": "Actual",
                }
            ],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Expected",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result.status == VerificationStatus.PARTIAL
        assert len(result.audits) == 1
        assert result.audits[0].metadata_mismatches == 1

    # ========================================================================
    # TEST: TRANSIENT ERROR WITH RETRY
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_transient_error_then_success(self, service, verify_use_case_mock):
        """Test transient error followed by successful retry."""
        video_id = "test_video_003"

        # First call fails with transient error, second succeeds
        verify_use_case_mock.execute.side_effect = [
            RemoteVerificationError("Failed to get remote video: timeout"),
            {
                "video_id": video_id,
                "status": "VERIFICATION_SUCCESS",
                "metadata_mismatches": [],
                "thumbnail_mismatch": None,
                "processing_status": {"is_complete": True},
                "privacy_verified": True,
                "final_privacy_status": "public",
                "rollback_status": "NOT_REQUIRED",
            },
        ]

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Title",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result.status == VerificationStatus.SUCCESS
        # Should have two audit entries - one for failure, one for success
        assert len(result.audits) == 2
        assert result.audits[0].status == VerificationStatus.FAILED
        assert result.audits[1].status == VerificationStatus.SUCCESS

    # ========================================================================
    # TEST: PERSISTENT TRANSIENT ERROR (MAX RETRIES)
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_persistent_transient_error_exceeds_max_retries(
        self, service, verify_use_case_mock
    ):
        """Test persistent transient error exhausts retries."""
        video_id = "test_video_004"

        verify_use_case_mock.execute.side_effect = RemoteVerificationError(
            "Failed to get remote video: connection timeout"
        )

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Title",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result.status == VerificationStatus.FAILED
        assert len(result.audits) == 3  # All 3 retries exhausted
        assert all(audit.status == VerificationStatus.FAILED for audit in result.audits)

    # ========================================================================
    # TEST: ROLLBACK REQUIRED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_rollback_required(self, service, verify_use_case_mock):
        """Test verification requiring rollback."""
        video_id = "test_video_005"

        verify_use_case_mock.execute.side_effect = RemoteVerificationError(
            "Verification failed: privacy update failed, rollback: ROLLBACK_SUCCESS"
        )

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Title",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result.status == VerificationStatus.ROLLED_BACK
        assert len(result.audits) == 1
        assert result.audits[0].rollback_required is True
        assert result.audits[0].rollback_status == "ATTEMPTED"

    # ========================================================================
    # TEST: RESULT STORAGE AND RETRIEVAL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_verification_result(self, service, verify_use_case_mock):
        """Test storing and retrieving verification result."""
        video_id = "test_video_006"

        verify_use_case_mock.execute.return_value = {
            "video_id": video_id,
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        result1 = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Title",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        # Retrieve stored result
        result2 = service.get_verification_result(video_id)

        assert result2 is not None
        assert result2.video_id == video_id
        assert result2.status == VerificationStatus.SUCCESS
        assert result2 == result1

    def test_get_verification_result_not_found(self, service):
        """Test retrieving non-existent result."""
        result = service.get_verification_result("non_existent_video")
        assert result is None

    def test_clear_verification_result(self, service, verify_use_case_mock):
        """Test clearing stored result."""
        video_id = "test_video_007"
        verify_use_case_mock.execute.return_value = {
            "video_id": video_id,
            "status": "VERIFICATION_SUCCESS",
            "metadata_mismatches": [],
            "thumbnail_mismatch": None,
            "processing_status": {"is_complete": True},
            "privacy_verified": True,
            "final_privacy_status": "public",
            "rollback_status": "NOT_REQUIRED",
        }

        # Store result (synchronous test, so use a regular call pattern)
        service.verification_results[video_id] = VerificationResult(
            video_id=video_id, status=VerificationStatus.SUCCESS
        )

        # Verify it's stored
        assert service.get_verification_result(video_id) is not None

        # Clear it
        service.clear_verification_result(video_id)

        # Verify it's gone
        assert service.get_verification_result(video_id) is None

    # ========================================================================
    # TEST: RESULT SERIALIZATION
    # ========================================================================

    def test_verification_result_to_dict(self):
        """Test serializing verification result to dict."""
        video_id = "test_video_008"
        result = VerificationResult(video_id=video_id, status=VerificationStatus.SUCCESS)

        audit = VerificationAudit(
            timestamp=datetime.now(UTC),
            status=VerificationStatus.SUCCESS,
            metadata_mismatches=0,
            thumbnail_mismatch=False,
            privacy_verified=True,
        )
        result.add_audit(audit)

        result_dict = result.to_dict()

        assert result_dict["video_id"] == video_id
        assert result_dict["status"] == "success"
        assert len(result_dict["audits"]) == 1
        assert result_dict["audits"][0]["privacy_verified"] is True
        assert result_dict["last_verification_at"] is not None

    def test_verification_audit_to_dict(self):
        """Test serializing audit to dict."""
        timestamp = datetime.now(UTC)
        audit = VerificationAudit(
            timestamp=timestamp,
            status=VerificationStatus.SUCCESS,
            metadata_mismatches=1,
            thumbnail_mismatch=True,
            privacy_verified=False,
            rollback_required=True,
            rollback_status="ROLLBACK_SUCCESS",
            error_message="Test error",
        )

        audit_dict = audit.to_dict()

        assert audit_dict["status"] == "success"
        assert audit_dict["metadata_mismatches"] == 1
        assert audit_dict["thumbnail_mismatch"] is True
        assert audit_dict["privacy_verified"] is False
        assert audit_dict["rollback_required"] is True
        assert audit_dict["rollback_status"] == "ROLLBACK_SUCCESS"
        assert audit_dict["error_message"] == "Test error"

    # ========================================================================
    # TEST: TRANSIENT ERROR DETECTION
    # ========================================================================

    def test_is_transient_error_timeout(self, service):
        """Test detecting timeout as transient."""
        assert service._is_transient_error("Failed: timeout occurred")

    def test_is_transient_error_connection(self, service):
        """Test detecting connection error as transient."""
        assert service._is_transient_error("Connection failed to remote")

    def test_is_transient_error_rate_limit(self, service):
        """Test detecting rate limit as transient."""
        assert service._is_transient_error("Rate limit exceeded, retry later")

    def test_is_transient_error_http_503(self, service):
        """Test detecting HTTP 503 as transient."""
        assert service._is_transient_error("HTTP 503 temporarily unavailable")

    def test_is_transient_error_http_502(self, service):
        """Test detecting HTTP 502 as transient."""
        assert service._is_transient_error("HTTP 502 bad gateway")

    def test_is_not_transient_error_auth(self, service):
        """Test that auth error is not transient."""
        assert not service._is_transient_error("Invalid credentials or permission denied")

    def test_is_not_transient_error_validation(self, service):
        """Test that validation error is not transient."""
        assert not service._is_transient_error("Invalid metadata: title is empty")

    # ========================================================================
    # TEST: NON-TRANSIENT ERROR (NO RETRY)
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_non_transient_error_no_retry(self, service, verify_use_case_mock):
        """Test non-transient error doesn't retry."""
        video_id = "test_video_009"

        verify_use_case_mock.execute.side_effect = RemoteVerificationError(
            "Invalid credentials: authentication failed"
        )

        result = await service.verify_with_retry(
            video_id=video_id,
            expected_title="Title",
            expected_description="Description",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result.status == VerificationStatus.FAILED
        # Only one audit entry since non-transient error doesn't retry
        assert len(result.audits) == 1
        # Verify execute was only called once
        assert verify_use_case_mock.execute.call_count == 1
