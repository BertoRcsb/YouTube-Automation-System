"""Verification service for remote publication verification with state tracking and retry logic."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import structlog

from src.application.use_cases.verifying.verify_remote_publication import (
    RemoteVerificationError,
    VerifyRemotePublicationUseCase,
)

logger = structlog.get_logger(__name__)


class VerificationStatus(StrEnum):
    """Verification workflow status."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


@dataclass
class VerificationAudit:
    """Audit trail for verification attempts."""

    timestamp: datetime
    status: VerificationStatus
    metadata_mismatches: int = 0
    thumbnail_mismatch: bool = False
    privacy_verified: bool = False
    rollback_required: bool = False
    rollback_status: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "status": self.status.value,
            "metadata_mismatches": self.metadata_mismatches,
            "thumbnail_mismatch": self.thumbnail_mismatch,
            "privacy_verified": self.privacy_verified,
            "rollback_required": self.rollback_required,
            "rollback_status": self.rollback_status,
            "error_message": self.error_message,
        }


@dataclass
class VerificationResult:
    """Complete verification result with audit trail."""

    video_id: str
    status: VerificationStatus
    audits: list[VerificationAudit] = field(default_factory=list)
    final_result: dict[str, Any] = field(default_factory=dict)
    last_verification_at: datetime | None = None

    def add_audit(self, audit: VerificationAudit) -> None:
        """Add audit entry."""
        self.audits.append(audit)
        self.last_verification_at = datetime.now(UTC)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for persistence."""
        return {
            "video_id": self.video_id,
            "status": self.status.value,
            "audits": [audit.to_dict() for audit in self.audits],
            "final_result": self.final_result,
            "last_verification_at": self.last_verification_at.isoformat()
            if self.last_verification_at
            else None,
        }


class VerificationService:
    """Service for remote video verification with retry logic and state tracking."""

    def __init__(self, verify_use_case: VerifyRemotePublicationUseCase, max_retries: int = 3):
        """Initialize verification service.

        Args:
            verify_use_case: The remote verification use case
            max_retries: Maximum number of retry attempts on transient failures
        """
        self.verify_use_case = verify_use_case
        self.max_retries = max_retries
        self.verification_results: dict[str, VerificationResult] = {}

    async def verify_with_retry(
        self,
        video_id: str,
        expected_title: str,
        expected_description: str,
        expected_tags: list[str],
        expected_category_id: str,
        expected_thumbnail_url: str | None = None,
        final_privacy_status: str = "public",
    ) -> VerificationResult:
        """Verify publication with automatic retry on transient failures.

        Args:
            video_id: YouTube video ID
            expected_title: Expected title
            expected_description: Expected description
            expected_tags: Expected tags
            expected_category_id: Expected category ID
            expected_thumbnail_url: Optional expected thumbnail URL
            final_privacy_status: Final privacy status to set

        Returns:
            VerificationResult with status and audit trail

        Note:
            Retries only on transient network errors, not on verification failures.
        """
        result = VerificationResult(video_id=video_id, status=VerificationStatus.PENDING)

        for attempt in range(self.max_retries):
            try:
                logger.info("verification_attempt", video_id=video_id, attempt=attempt + 1)

                result.status = VerificationStatus.IN_PROGRESS
                use_case_result = await self.verify_use_case.execute(
                    video_id=video_id,
                    expected_title=expected_title,
                    expected_description=expected_description,
                    expected_tags=expected_tags,
                    expected_category_id=expected_category_id,
                    expected_thumbnail_url=expected_thumbnail_url,
                    final_privacy_status=final_privacy_status,
                )

                # Process result
                result.final_result = use_case_result
                metadata_mismatches = len(use_case_result.get("metadata_mismatches", []))
                thumbnail_mismatch = use_case_result.get("thumbnail_mismatch") is not None
                privacy_verified = use_case_result.get("privacy_verified", False)

                # Determine status
                if use_case_result["status"] == "VERIFICATION_SUCCESS":
                    result.status = VerificationStatus.SUCCESS
                elif use_case_result["status"] == "VERIFICATION_PARTIAL":
                    result.status = VerificationStatus.PARTIAL
                else:
                    result.status = VerificationStatus.FAILED

                # Add audit
                audit = VerificationAudit(
                    timestamp=datetime.now(UTC),
                    status=result.status,
                    metadata_mismatches=metadata_mismatches,
                    thumbnail_mismatch=thumbnail_mismatch,
                    privacy_verified=privacy_verified,
                    rollback_required=False,
                )
                result.add_audit(audit)

                logger.info("verification_success", video_id=video_id, status=result.status.value)
                self.verification_results[video_id] = result
                return result

            except RemoteVerificationError as e:
                error_msg = str(e)
                is_transient = self._is_transient_error(error_msg)
                rollback_required = "rollback" in error_msg.lower()

                audit = VerificationAudit(
                    timestamp=datetime.now(UTC),
                    status=VerificationStatus.ROLLED_BACK
                    if rollback_required
                    else VerificationStatus.FAILED,
                    metadata_mismatches=0,
                    thumbnail_mismatch=False,
                    privacy_verified=False,
                    rollback_required=rollback_required,
                    rollback_status="ATTEMPTED" if rollback_required else None,
                    error_message=error_msg,
                )
                result.add_audit(audit)

                if rollback_required:
                    result.status = VerificationStatus.ROLLED_BACK
                    logger.error("verification_rolled_back", video_id=video_id, error=error_msg)
                    self.verification_results[video_id] = result
                    return result

                if is_transient and attempt < self.max_retries - 1:
                    logger.warning(
                        "verification_transient_error_retry",
                        video_id=video_id,
                        attempt=attempt + 1,
                        error=error_msg,
                    )
                    continue

                result.status = VerificationStatus.FAILED
                logger.error("verification_failed", video_id=video_id, error=error_msg)
                self.verification_results[video_id] = result
                return result

        result.status = VerificationStatus.FAILED
        logger.error("verification_max_retries_exceeded", video_id=video_id)
        self.verification_results[video_id] = result
        return result

    def get_verification_result(self, video_id: str) -> VerificationResult | None:
        """Get stored verification result.

        Args:
            video_id: YouTube video ID

        Returns:
            VerificationResult if exists, None otherwise
        """
        return self.verification_results.get(video_id)

    def clear_verification_result(self, video_id: str) -> None:
        """Clear stored verification result.

        Args:
            video_id: YouTube video ID
        """
        self.verification_results.pop(video_id, None)

    def _is_transient_error(self, error_msg: str) -> bool:
        """Determine if error is transient (should retry).

        Args:
            error_msg: Error message

        Returns:
            True if transient, False otherwise
        """
        transient_indicators = [
            "timeout",
            "connection",
            "temporarily unavailable",
            "rate limit",
            "503",
            "502",
        ]
        error_lower = error_msg.lower()
        return any(indicator in error_lower for indicator in transient_indicators)
