"""Remote verifier for published videos on YouTube."""

from dataclasses import dataclass, field
from typing import Any

import structlog

from src.infrastructure.youtube.youtube_client import YouTubeClient

logger = structlog.get_logger(__name__)


@dataclass
class VerificationState:
    """Tracks pre-state and post-state for verification."""

    video_id: str
    pre_state: dict[str, Any] = field(default_factory=dict)
    post_state: dict[str, Any] = field(default_factory=dict)
    expected_metadata: dict[str, Any] = field(default_factory=dict)


class RemoteVerificationError(Exception):
    """Raised when remote verification fails."""

    pass


class VerifyRemotePublicationUseCase:
    """Verify a published video on YouTube with rollback capability."""

    def __init__(self, youtube_client: YouTubeClient):
        self.youtube_client = youtube_client

    async def execute(
        self,
        video_id: str,
        expected_title: str,
        expected_description: str,
        expected_tags: list[str],
        expected_category_id: str,
        expected_thumbnail_url: str | None = None,
        final_privacy_status: str = "public",
    ) -> dict[str, Any]:
        """
        Verify a published video and set final privacy status with rollback on failure.

        Args:
            video_id: YouTube video ID
            expected_title: Expected title
            expected_description: Expected description
            expected_tags: Expected tags
            expected_category_id: Expected category ID
            expected_thumbnail_url: Optional expected thumbnail URL to verify
            final_privacy_status: Final privacy status to set (default: public)

        Returns:
            Verification result with status, mismatches, and rollback info

        Raises:
            RemoteVerificationError: On critical failures that require rollback
        """
        logger.info("remote_verification_start", video_id=video_id)

        state = VerificationState(
            video_id=video_id,
            expected_metadata={
                "title": expected_title,
                "description": expected_description,
                "tags": expected_tags,
                "category_id": expected_category_id,
                "thumbnail_url": expected_thumbnail_url,
            },
        )

        try:
            # Step 1: GET remote - capture pre-state
            logger.info("step_get_remote", video_id=video_id)
            state.pre_state = await self._get_remote(video_id)

            # Step 2: Verify metadata
            logger.info("step_verify_metadata", video_id=video_id)
            metadata_mismatches = await self._verify_metadata(state)

            # Step 3: Verify thumbnail if URL provided
            logger.info("step_verify_thumbnail", video_id=video_id)
            thumbnail_mismatch = None
            if expected_thumbnail_url:
                thumbnail_mismatch = await self._verify_thumbnail(state)

            # Step 4: Verify processing status
            logger.info("step_verify_processing", video_id=video_id)
            processing_status = await self._verify_processing(video_id)

            # ================================================================
            # CRITICAL GATE (ERR-WS08-002 fix): ALL mismatches MUST be known
            # BEFORE the video is ever made public. If anything doesn't match
            # the expected metadata/thumbnail, _set_final_privacy() is NEVER
            # called and the video remains in its current (private) state.
            # ================================================================
            has_mismatches = bool(metadata_mismatches or thumbnail_mismatch)

            if has_mismatches:
                logger.error(
                    "verification_blocked_before_public_transition",
                    video_id=video_id,
                    metadata_issues=len(metadata_mismatches),
                    thumbnail_issue=thumbnail_mismatch is not None,
                )
                return {
                    "video_id": video_id,
                    "status": "VERIFICATION_BLOCKED_MISMATCH",
                    "metadata_mismatches": metadata_mismatches,
                    "thumbnail_mismatch": thumbnail_mismatch,
                    "processing_status": processing_status,
                    "privacy_verified": False,
                    "final_privacy_status": state.pre_state.get("privacy_status"),
                    "rollback_status": "NOT_REQUIRED",
                }

            # Step 5: Set final privacy — only reached when there are NO mismatches
            logger.info("step_set_final_privacy", video_id=video_id, privacy=final_privacy_status)
            await self._set_final_privacy(video_id, final_privacy_status)

            # Step 6: GET again to verify privacy was set
            logger.info("step_verify_privacy", video_id=video_id)
            state.post_state = await self._get_remote(video_id)
            privacy_verified = await self._verify_privacy(state, final_privacy_status)

            if not privacy_verified:
                # ERR-WS08-003 fix: the public transition was requested but the
                # readback shows it didn't take effect. Do not silently accept
                # this — actively attempt to roll back to a safe (private) state.
                logger.error(
                    "privacy_readback_mismatch_attempting_rollback",
                    video_id=video_id,
                    expected=final_privacy_status,
                    actual=state.post_state.get("privacy_status"),
                )
                rollback_status = await self._attempt_rollback(video_id)
                return {
                    "video_id": video_id,
                    "status": "VERIFICATION_FAILED_PRIVACY_MISMATCH",
                    "metadata_mismatches": metadata_mismatches,
                    "thumbnail_mismatch": thumbnail_mismatch,
                    "processing_status": processing_status,
                    "privacy_verified": False,
                    "final_privacy_status": final_privacy_status,
                    "rollback_status": rollback_status,
                }

            logger.info("verification_success", video_id=video_id)

            return {
                "video_id": video_id,
                "status": "VERIFICATION_SUCCESS",
                "metadata_mismatches": metadata_mismatches,
                "thumbnail_mismatch": thumbnail_mismatch,
                "processing_status": processing_status,
                "privacy_verified": privacy_verified,
                "final_privacy_status": final_privacy_status,
                "rollback_status": "NOT_REQUIRED",
            }

        except RemoteVerificationError as e:
            logger.error("critical_verification_failure", video_id=video_id, error=str(e))
            # Critical failure - attempt rollback
            rollback_result = await self._attempt_rollback(video_id)
            raise RemoteVerificationError(
                f"Verification failed: {e}, rollback: {rollback_result}"
            ) from e
        except Exception as e:
            logger.error("unexpected_verification_error", video_id=video_id, error=str(e))
            raise RemoteVerificationError(f"Unexpected error during verification: {e}") from e

    async def _get_remote(self, video_id: str) -> dict[str, Any]:
        """GET remote - fetch current video metadata from YouTube."""
        try:
            details = await self.youtube_client.get_video_details(video_id)
            status = await self.youtube_client.get_video_status(video_id)

            return {
                "video_id": video_id,
                "title": details.get("title"),
                "description": details.get("description"),
                "tags": details.get("tags", []),
                "category_id": details.get("category_id"),
                "privacy_status": status.get("privacy_status"),
                "upload_status": status.get("upload_status"),
                "processing_status": status.get("processing_status"),
                "thumbnails": details.get("thumbnails", {}),
                "timestamp": details.get("published_at"),
            }
        except Exception as e:
            raise RemoteVerificationError(f"Failed to get remote video: {e}") from e

    async def _verify_metadata(self, state: VerificationState) -> list[dict[str, Any]]:
        """Verify metadata matches expected values."""
        mismatches: list[dict[str, Any]] = []

        # Title verification
        if state.pre_state.get("title") != state.expected_metadata["title"]:
            mismatches.append(
                {
                    "field": "title",
                    "expected": state.expected_metadata["title"],
                    "actual": state.pre_state.get("title"),
                }
            )

        # Description verification
        if state.pre_state.get("description") != state.expected_metadata["description"]:
            mismatches.append(
                {
                    "field": "description",
                    "expected": state.expected_metadata["description"],
                    "actual": state.pre_state.get("description"),
                }
            )

        # Tags verification - order-independent
        expected_tags = set(state.expected_metadata.get("tags", []))
        actual_tags = set(state.pre_state.get("tags", []))
        if expected_tags != actual_tags:
            mismatches.append(
                {
                    "field": "tags",
                    "expected": list(expected_tags),
                    "actual": list(actual_tags),
                    "missing": list(expected_tags - actual_tags),
                    "extra": list(actual_tags - expected_tags),
                }
            )

        # Category ID verification
        if state.pre_state.get("category_id") != state.expected_metadata["category_id"]:
            mismatches.append(
                {
                    "field": "category_id",
                    "expected": state.expected_metadata["category_id"],
                    "actual": state.pre_state.get("category_id"),
                }
            )

        logger.info("metadata_verification_complete", mismatches=len(mismatches))
        return mismatches

    async def _verify_thumbnail(self, state: VerificationState) -> dict[str, Any] | None:
        """Verify thumbnail by comparing pre-state and expected URL."""
        expected_url = state.expected_metadata.get("thumbnail_url")
        if not expected_url:
            return None

        thumbnails = state.pre_state.get("thumbnails", {})
        actual_urls = {key: value.get("url") for key, value in thumbnails.items()}

        # Check if expected URL is in any of the thumbnails
        url_found = any(expected_url == url for url in actual_urls.values())

        if not url_found:
            mismatch = {
                "field": "thumbnail",
                "expected": expected_url,
                "actual": actual_urls,
                "match": False,
            }
            logger.warning("thumbnail_mismatch", mismatch=mismatch)
            return mismatch

        logger.info("thumbnail_verified")
        return None

    async def _verify_processing(self, video_id: str) -> dict[str, Any]:
        """Verify video processing status."""
        try:
            status = await self.youtube_client.get_video_status(video_id)
            processing_status = status.get("processing_status")

            return {
                "status": processing_status,
                "is_complete": processing_status == "succeeded",
            }
        except Exception as e:
            logger.warning("processing_verification_failed", error=str(e))
            return {"status": "unknown", "is_complete": False}

    async def _set_final_privacy(self, video_id: str, privacy_status: str) -> None:
        """Set final privacy status."""
        try:
            await self.youtube_client.update_video_privacy(video_id, privacy_status)
            logger.info("final_privacy_set", video_id=video_id, privacy=privacy_status)
        except Exception as e:
            raise RemoteVerificationError(f"Failed to set final privacy: {e}") from e

    async def _verify_privacy(self, state: VerificationState, expected_privacy: str) -> bool:
        """Verify privacy status was set correctly."""
        actual_privacy = state.post_state.get("privacy_status")
        matches = actual_privacy == expected_privacy

        logger.info(
            "privacy_verification_complete",
            expected=expected_privacy,
            actual=actual_privacy,
            matches=matches,
        )

        return matches

    async def _attempt_rollback(self, video_id: str) -> str:
        """Attempt rollback by setting video to private."""
        try:
            logger.info("rollback_attempt_start", video_id=video_id)
            await self.youtube_client.update_video_privacy(video_id, "private")

            # Verify rollback succeeded
            status = await self.youtube_client.get_video_status(video_id)
            privacy = status.get("privacy_status")

            if privacy == "private":
                logger.info("rollback_success", video_id=video_id)
                return "ROLLBACK_SUCCESS"
            logger.error("rollback_verification_failed", video_id=video_id, privacy=privacy)
            return "ROLLBACK_FAILED"

        except Exception as e:
            logger.error("rollback_failed", video_id=video_id, error=str(e))
            return "ROLLBACK_FAILED"
