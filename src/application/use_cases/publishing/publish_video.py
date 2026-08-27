"""Publish a video to YouTube with proper state management."""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import structlog

from src.application.ports.youtube_gateway import YouTubeGatewayPort
from src.application.use_cases.verifying.verify_remote_publication import (
    RemoteVerificationError,
    VerifyRemotePublicationUseCase,
)
from src.application.workflow.contracts import RemotePublicationDraft
from src.domain.enums.publication_status import PublicationStatus
from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)

# Processing wait configuration (FIX 12)
PROCESSING_POLL_INTERVAL_SECONDS = 5  # Check every 5 seconds
PROCESSING_POLL_MAX_ATTEMPTS = 120  # 10 minutes total (120 * 5 seconds)


class PublishVideoUseCase:
    """Publish a video to YouTube: upload (PRIVATE) → metadata → thumbnail → verify → optional publish."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        publication_repo: PublicationRepositoryImpl,
        youtube_gateway: YouTubeGatewayPort,
        verifier: VerifyRemotePublicationUseCase | None = None,
    ):
        self.video_repo = video_repo
        self.publication_repo = publication_repo
        self.youtube_gateway = youtube_gateway
        self.verifier = verifier

    async def _wait_for_processing(self, video_id: str) -> bool:
        """
        Poll YouTube for processing completion (FIX 12).

        Args:
            video_id: YouTube video ID to monitor

        Returns:
            True if processing succeeded, False if failed or timed out
        """
        for attempt in range(PROCESSING_POLL_MAX_ATTEMPTS):
            try:
                status = await self.youtube_gateway.get_video_status(video_id)
                processing_status = status.get("processing_status")

                logger.info(
                    "processing_poll",
                    video_id=video_id,
                    attempt=attempt + 1,
                    max_attempts=PROCESSING_POLL_MAX_ATTEMPTS,
                    processing_status=processing_status,
                )

                if processing_status == "succeeded":
                    logger.info("processing_succeeded", video_id=video_id, attempts=attempt + 1)
                    return True

                if processing_status in {"failed", "cancelled"}:
                    failure_reason = status.get("failure_reason", "Unknown")
                    logger.error(
                        "processing_failed",
                        video_id=video_id,
                        processing_status=processing_status,
                        failure_reason=failure_reason,
                    )
                    return False

                # Still processing or in unknown state — wait and retry
                await asyncio.sleep(PROCESSING_POLL_INTERVAL_SECONDS)

            except Exception as e:
                logger.warning(
                    "processing_poll_error",
                    video_id=video_id,
                    attempt=attempt + 1,
                    error=str(e),
                )
                await asyncio.sleep(PROCESSING_POLL_INTERVAL_SECONDS)

        # Timed out
        logger.error(
            "processing_timeout",
            video_id=video_id,
            total_seconds=PROCESSING_POLL_MAX_ATTEMPTS * PROCESSING_POLL_INTERVAL_SECONDS,
        )
        return False

    async def execute(
        self,
        video_id: UUID,
        file_path: str,
        title: str,
        description: str,
        tags: list[str],
        thumbnail_path: str | None = None,
        final_privacy: str = "private",
    ) -> dict:
        """
        Publish video through full flow: upload (PRIVATE) -> metadata -> thumbnail -> publish.

        Args:
            video_id: Internal video ID
            file_path: Path to video file to upload
            title: Video title
            description: Video description
            tags: Video tags
            thumbnail_path: Optional path to thumbnail image
            final_privacy: Final privacy status ("private", "unlisted", or "public")

        Returns:
            Publication result with youtube_video_id and status

        Raises:
            ValueError: If video/publication not found or validation fails
        """
        logger.info("publication_start", video_id=str(video_id), final_privacy=final_privacy)

        draft = RemotePublicationDraft(video_id=str(video_id), privacy=final_privacy)

        try:
            # Get video and publication records
            video = await self.video_repo.find_by_id(video_id)
            if not video:
                raise ValueError(f"Video {video_id} not found")

            publication = await self.publication_repo.find_by_video(video_id)
            if not publication:
                raise ValueError(f"Publication for {video_id} not found")

            # Check if approved — BLOCKING GATE
            if publication.status != PublicationStatus.APPROVED:
                raise ValueError(f"Video not approved. Status: {publication.status.value}")

            # ===== STEP 1: UPLOAD PRIVATE =====
            publication.start_publishing()
            await self.publication_repo.save(publication)

            draft.processing_status = "UPLOADING"
            draft.updated_at = datetime.now(UTC)

            youtube_video_id = await self.youtube_gateway.upload_video(
                file_path=file_path,
                title=title,
                description=description,
                tags=tags,
                category_id="20",
                privacy_status="private",  # Always PRIVATE on upload
            )
            draft.youtube_video_id = youtube_video_id
            draft.processing_status = "UPLOADED"
            draft.updated_at = datetime.now(UTC)

            logger.info(
                "upload_complete",
                video_id=str(video_id),
                youtube_video_id=youtube_video_id,
            )

            # ===== STEP 2: VERIFY UPLOAD & PRIVACY =====
            status = await self.youtube_gateway.get_video_status(youtube_video_id)
            if status.get("privacy_status") != "private":
                raise ValueError(
                    f"Video privacy validation failed. "
                    f"Expected 'private', got '{status.get('privacy_status')}'"
                )

            draft.processing_status = "READY"
            draft.updated_at = datetime.now(UTC)

            logger.info(
                "privacy_verified",
                video_id=str(video_id),
                youtube_video_id=youtube_video_id,
                privacy="private",
            )

            # ===== STEP 3: UPDATE METADATA =====
            draft.metadata_apply_status = "APPLYING"
            draft.updated_at = datetime.now(UTC)

            try:
                await self.youtube_gateway.update_video_metadata(
                    youtube_video_id, title, description, tags
                )
                draft.metadata_apply_status = "APPLIED"

                logger.info(
                    "metadata_applied",
                    video_id=str(video_id),
                    youtube_video_id=youtube_video_id,
                )
            except Exception as e:
                draft.metadata_apply_status = "FAILED"
                draft.metadata_error = str(e)
                logger.error(
                    "metadata_failed",
                    video_id=str(video_id),
                    youtube_video_id=youtube_video_id,
                    error=str(e),
                )
                raise

            # ===== STEP 4: SET THUMBNAIL (if provided) =====
            if thumbnail_path:
                draft.thumbnail_apply_status = "APPLYING"
                draft.updated_at = datetime.now(UTC)

                try:
                    await self.youtube_gateway.set_thumbnail(youtube_video_id, thumbnail_path)
                    draft.thumbnail_apply_status = "APPLIED"

                    logger.info(
                        "thumbnail_applied",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                    )
                except Exception as e:
                    draft.thumbnail_apply_status = "FAILED"
                    draft.thumbnail_error = str(e)
                    logger.error(
                        "thumbnail_failed",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        error=str(e),
                    )
                    raise
            else:
                draft.thumbnail_apply_status = "SKIPPED"

            # ===== STEP 4.5: WAIT FOR PROCESSING (FIX 12) =====
            # Only wait if we need to change privacy (i.e., publishing to public/unlisted)
            # YouTube requires processing to be complete before changing privacy
            if final_privacy != "private":
                draft.processing_status = "PROCESSING"
                draft.updated_at = datetime.now(UTC)

                logger.info(
                    "processing_wait_start",
                    video_id=str(video_id),
                    youtube_video_id=youtube_video_id,
                )

                processing_succeeded = await self._wait_for_processing(youtube_video_id)

                if not processing_succeeded:
                    # Processing failed or timed out — keep video PRIVATE for safety
                    logger.warning(
                        "processing_failed_staying_private",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        requested_privacy=final_privacy,
                    )
                    draft.privacy = "private"  # Override to stay PRIVATE
                    draft.processing_status = "FAILED"
                    draft.updated_at = datetime.now(UTC)

                    # Continue but don't attempt privacy change
                    final_privacy = "private"
                else:
                    draft.processing_status = "SUCCEEDED"
                    draft.updated_at = datetime.now(UTC)

            # ===== STEP 5: PRE-PUBLIC VERIFICATION (FIX13-14) =====
            draft.verification_status = "SKIPPED"
            draft.rollback_status = "NOT_REQUIRED"

            if final_privacy != "private" and self.verifier:
                draft.verification_status = "VERIFYING"
                draft.updated_at = datetime.now(UTC)

                try:
                    logger.info(
                        "pre_public_verification_start",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                    )

                    verification_result = await self.verifier.execute(
                        video_id=youtube_video_id,
                        expected_title=title,
                        expected_description=description,
                        expected_tags=tags,
                        expected_category_id="20",
                        expected_thumbnail_url=None,
                        final_privacy_status=final_privacy,
                    )
                except RemoteVerificationError as e:
                    draft.verification_status = "VERIFICATION_FAILED"
                    draft.rollback_status = "ROLLBACK_ATTEMPTED"
                    draft.verification_error = str(e)
                    logger.error(
                        "pre_public_verification_failed_with_rollback",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        error=str(e),
                    )
                    raise
                except Exception as e:
                    draft.verification_status = "VERIFICATION_ERROR"
                    draft.rollback_status = "ERROR"
                    draft.verification_error = str(e)
                    logger.error(
                        "verification_unexpected_error",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        error=str(e),
                    )
                    raise

                draft.verification_status = verification_result["status"]
                draft.rollback_status = verification_result.get("rollback_status", "NOT_REQUIRED")

                logger.info(
                    "pre_public_verification_complete",
                    video_id=str(video_id),
                    youtube_video_id=youtube_video_id,
                    status=draft.verification_status,
                    rollback_status=draft.rollback_status,
                )

                # ==============================================================
                # BLOCKING GATE (ERR-WS08-002 fix): the verifier only sets the
                # video public when there are NO mismatches AND the privacy
                # readback succeeded. Any other returned status (e.g.
                # VERIFICATION_BLOCKED_MISMATCH, VERIFICATION_FAILED_PRIVACY_MISMATCH)
                # means the video was NOT made public and this publication must
                # be blocked — raised outside the try/except above so the
                # specific status/rollback_status are NOT overwritten by the
                # generic exception handlers.
                # ==============================================================
                if draft.verification_status != "VERIFICATION_SUCCESS":
                    draft.verification_error = (
                        "Pre-public verification blocked publication: "
                        f"{draft.verification_status}"
                    )
                    logger.error(
                        "pre_public_verification_blocked",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        status=draft.verification_status,
                        rollback_status=draft.rollback_status,
                        metadata_mismatches=verification_result.get("metadata_mismatches"),
                        thumbnail_mismatch=verification_result.get("thumbnail_mismatch"),
                    )
                    raise RemoteVerificationError(draft.verification_error)

                # Privacy confirmed public by the verifier only when
                # verification succeeded with no mismatches.
                draft.privacy = final_privacy
            elif final_privacy != "private":
                # No verifier but need to set public - fallback to direct privacy update
                logger.warning(
                    "no_verifier_available_fallback_to_direct_privacy",
                    video_id=str(video_id),
                    youtube_video_id=youtube_video_id,
                )

                try:
                    await self.youtube_gateway.update_video_privacy(
                        youtube_video_id, final_privacy
                    )
                    draft.privacy = final_privacy

                    logger.info(
                        "privacy_updated",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        privacy=final_privacy,
                    )
                except Exception as e:
                    logger.error(
                        "privacy_update_failed",
                        video_id=str(video_id),
                        youtube_video_id=youtube_video_id,
                        error=str(e),
                    )
                    raise

            # ===== MARK PUBLISHED =====
            publication.mark_published()
            await self.publication_repo.save(publication)

            draft.updated_at = datetime.now(UTC)

            logger.info(
                "video_published",
                video_id=str(video_id),
                youtube_video_id=youtube_video_id,
                privacy=draft.privacy,
            )

            return {
                "video_id": str(video_id),
                "youtube_video_id": youtube_video_id,
                "status": "published",
                "privacy": draft.privacy,
                "metadata_status": draft.metadata_apply_status,
                "thumbnail_status": draft.thumbnail_apply_status,
                "verification_status": draft.verification_status,
                "rollback_status": draft.rollback_status,
            }

        except Exception as e:
            logger.error(
                "publication_failed",
                video_id=str(video_id),
                error=str(e),
            )
            publication = await self.publication_repo.find_by_video(video_id)
            if publication is not None:
                publication.mark_failed()
                await self.publication_repo.save(publication)
            raise
