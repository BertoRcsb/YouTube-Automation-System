"""Tests for RemoteVerificationUseCase — verify published videos on YouTube."""

from unittest.mock import AsyncMock

import pytest

from src.application.use_cases.verifying.verify_remote_publication import (
    RemoteVerificationError,
    VerifyRemotePublicationUseCase,
)


@pytest.mark.unit
class TestVerifyRemotePublicationUseCase:
    """Test suite for remote video verification."""

    @pytest.fixture
    def youtube_client_mock(self):
        """Create mock YouTube client."""
        return AsyncMock()

    @pytest.fixture
    def use_case(self, youtube_client_mock):
        """Create use case instance."""
        return VerifyRemotePublicationUseCase(youtube_client_mock)

    # ========================================================================
    # TEST: HAPPY PATH - SUCCESSFUL VERIFICATION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_success(self, use_case, youtube_client_mock):
        """Test successful verification with all metadata correct."""
        video_id = "test_video_001"
        expected_title = "Test Video Title"
        expected_description = "This is a test video description"
        expected_tags = ["gaming", "arma", "test"]
        expected_category_id = "20"
        expected_thumbnail_url = "https://img.youtube.com/vi/test_video_001/maxresdefault.jpg"

        # Mock get_video_details (called twice: before and after privacy update)
        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": expected_title,
                "description": expected_description,
                "tags": expected_tags,
                "category_id": expected_category_id,
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {
                    "maxresdefault": {"url": expected_thumbnail_url},
                    "standard": {"url": "https://img.youtube.com/vi/test_video_001/sddefault.jpg"},
                },
            },
            # Post-state after privacy update
            {
                "video_id": video_id,
                "title": expected_title,
                "description": expected_description,
                "tags": expected_tags,
                "category_id": expected_category_id,
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {
                    "maxresdefault": {"url": expected_thumbnail_url},
                },
            },
        ]

        # Mock get_video_status (called 3 times: initial, processing check, after privacy)
        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
                "failure_reason": None,
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
                "failure_reason": None,
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
                "failure_reason": None,
            },
        ]

        # Mock update_video_privacy
        youtube_client_mock.update_video_privacy.return_value = {"id": video_id, "status": "public"}

        result = await use_case.execute(
            video_id=video_id,
            expected_title=expected_title,
            expected_description=expected_description,
            expected_tags=expected_tags,
            expected_category_id=expected_category_id,
            expected_thumbnail_url=expected_thumbnail_url,
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_SUCCESS"
        assert result["video_id"] == video_id
        assert result["metadata_mismatches"] == []
        assert result["thumbnail_mismatch"] is None
        assert result["processing_status"]["is_complete"] is True
        assert result["privacy_verified"] is True
        assert result["final_privacy_status"] == "public"
        assert result["rollback_status"] == "NOT_REQUIRED"

    # ========================================================================
    # TEST: METADATA MISMATCH - TITLE INCORRECT
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_metadata_mismatch_title(self, use_case, youtube_client_mock):
        """Test verification fails when title doesn't match."""
        video_id = "test_video_002"
        expected_title = "Expected Title"
        actual_title = "Actual Different Title"

        # Mock get_video_details (called twice: before and after)
        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": actual_title,  # Different!
                "description": "Description",
                "tags": ["tag1"],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            # Post-state
            {
                "video_id": video_id,
                "title": actual_title,
                "description": "Description",
                "tags": ["tag1"],
                "category_id": "20",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        # Mock get_video_status (called 3 times)
        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title=expected_title,
            expected_description="Description",
            expected_tags=["tag1"],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_BLOCKED_MISMATCH"
        assert len(result["metadata_mismatches"]) > 0
        title_mismatch = next(
            (m for m in result["metadata_mismatches"] if m["field"] == "title"), None
        )
        assert title_mismatch is not None
        assert title_mismatch["expected"] == expected_title
        assert title_mismatch["actual"] == actual_title

        # CRITICAL (ERR-WS08-002): a metadata mismatch must NEVER result in the
        # video being made public.
        youtube_client_mock.update_video_privacy.assert_not_called()
        assert result["privacy_verified"] is False

    # ========================================================================
    # TEST: METADATA MISMATCH - TAGS MISSING/EXTRA
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_metadata_mismatch_tags(self, use_case, youtube_client_mock):
        """Test verification detects missing and extra tags."""
        video_id = "test_video_003"
        expected_tags = ["gaming", "arma", "competitive"]
        actual_tags = ["gaming", "tutorial"]  # Missing arma, competitive; extra tutorial

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": actual_tags,
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": actual_tags,
                "category_id": "20",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Title",
            expected_description="Desc",
            expected_tags=expected_tags,
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_BLOCKED_MISMATCH"
        tags_mismatch = next(
            (m for m in result["metadata_mismatches"] if m["field"] == "tags"), None
        )
        assert tags_mismatch is not None
        assert "arma" in tags_mismatch["missing"]
        assert "competitive" in tags_mismatch["missing"]
        assert "tutorial" in tags_mismatch["extra"]

        # CRITICAL (ERR-WS08-002): a metadata mismatch must NEVER result in the
        # video being made public.
        youtube_client_mock.update_video_privacy.assert_not_called()

    # ========================================================================
    # TEST: THUMBNAIL MISMATCH
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_thumbnail_mismatch(self, use_case, youtube_client_mock):
        """Test verification detects thumbnail mismatch."""
        video_id = "test_video_004"
        expected_thumbnail_url = "https://img.youtube.com/vi/test_video_004/maxresdefault.jpg"
        actual_thumbnail_url = "https://img.youtube.com/vi/test_video_004/sddefault.jpg"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {
                    "standard": {"url": actual_thumbnail_url},  # Different URL!
                },
            },
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {
                    "standard": {"url": actual_thumbnail_url},
                },
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Title",
            expected_description="Desc",
            expected_tags=[],
            expected_category_id="20",
            expected_thumbnail_url=expected_thumbnail_url,
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_BLOCKED_MISMATCH"
        assert result["thumbnail_mismatch"] is not None
        assert result["thumbnail_mismatch"]["match"] is False
        assert result["thumbnail_mismatch"]["expected"] == expected_thumbnail_url
        assert actual_thumbnail_url in result["thumbnail_mismatch"]["actual"].values()

        # CRITICAL (ERR-WS08-002): a thumbnail mismatch must NEVER result in
        # the video being made public.
        youtube_client_mock.update_video_privacy.assert_not_called()

    # ========================================================================
    # TEST: PROCESSING NOT COMPLETE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_processing_incomplete(self, use_case, youtube_client_mock):
        """Test verification handles incomplete processing."""
        video_id = "test_video_005"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        # Processing still in progress (called 3 times)
        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "processing",  # Still processing!
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "processing",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "processing",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Title",
            expected_description="Desc",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        # Verification succeeds but processing is not complete
        assert result["processing_status"]["is_complete"] is False
        assert result["processing_status"]["status"] == "processing"

    # ========================================================================
    # TEST: PRIVACY VERIFICATION FAILURE - TRIGGERS ROLLBACK
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_privacy_failure_triggers_rollback_success(
        self, use_case, youtube_client_mock
    ):
        """Test that privacy verification failure triggers rollback."""
        video_id = "test_video_006"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            # Post-state: privacy NOT updated to public!
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",  # Still private!
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            # After rollback attempt
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        # Update fails to apply
        youtube_client_mock.update_video_privacy.side_effect = [
            Exception("Failed to update privacy"),  # Update fails
            None,  # Rollback succeeds
        ]

        # This should trigger a critical error and rollback
        with pytest.raises(RemoteVerificationError):
            await use_case.execute(
                video_id=video_id,
                expected_title="Title",
                expected_description="Desc",
                expected_tags=[],
                expected_category_id="20",
                final_privacy_status="public",
            )

    # ========================================================================
    # TEST: ROLLBACK SUCCESSFUL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_rollback_success(self, use_case, youtube_client_mock):
        """Test successful rollback when critical failure occurs."""
        video_id = "test_video_007"

        youtube_client_mock.get_video_details.return_value = {
            "video_id": video_id,
            "title": "Title",
            "description": "Desc",
            "tags": [],
            "category_id": "20",
            "privacy_status": "private",
            "published_at": "2026-01-01T00:00:00Z",
            "thumbnails": {},
        }

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            # Rollback status
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        # Update fails
        youtube_client_mock.update_video_privacy.side_effect = Exception("Failed to set privacy")

        with pytest.raises(RemoteVerificationError) as exc_info:
            await use_case.execute(
                video_id=video_id,
                expected_title="Title",
                expected_description="Desc",
                expected_tags=[],
                expected_category_id="20",
                final_privacy_status="public",
            )

        assert "rollback" in str(exc_info.value).lower()

    # ========================================================================
    # TEST: ROLLBACK FAILED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_rollback_failed(self, use_case, youtube_client_mock):
        """Test rollback failure when privacy cannot be reverted."""
        video_id = "test_video_008"

        youtube_client_mock.get_video_details.return_value = {
            "video_id": video_id,
            "title": "Title",
            "description": "Desc",
            "tags": [],
            "category_id": "20",
            "privacy_status": "private",
            "published_at": "2026-01-01T00:00:00Z",
            "thumbnails": {},
        }

        # Both update attempts fail
        youtube_client_mock.update_video_privacy.side_effect = Exception("API Error")

        youtube_client_mock.get_video_status.return_value = {
            "privacy_status": "private",
            "upload_status": "processed",
            "processing_status": "succeeded",
        }

        with pytest.raises(RemoteVerificationError):
            await use_case.execute(
                video_id=video_id,
                expected_title="Title",
                expected_description="Desc",
                expected_tags=[],
                expected_category_id="20",
                final_privacy_status="public",
            )

    # ========================================================================
    # TEST: NO THUMBNAIL VERIFICATION (OPTIONAL)
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_no_thumbnail_check(self, use_case, youtube_client_mock):
        """Test verification skips thumbnail check when no URL provided."""
        video_id = "test_video_009"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Title",
            expected_description="Desc",
            expected_tags=[],
            expected_category_id="20",
            expected_thumbnail_url=None,  # No thumbnail check
            final_privacy_status="public",
        )

        assert result["thumbnail_mismatch"] is None
        assert result["status"] == "VERIFICATION_SUCCESS"

    # ========================================================================
    # TEST: MULTIPLE MISMATCHES
    # ========================================================================

    @pytest.mark.asyncio
    async def test_verify_multiple_metadata_mismatches(self, use_case, youtube_client_mock):
        """Test verification reports multiple metadata mismatches."""
        video_id = "test_video_010"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Wrong Title",  # Mismatch 1
                "description": "Wrong Description",  # Mismatch 2
                "tags": ["wrong"],  # Mismatch 3
                "category_id": "21",  # Mismatch 4
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            {
                "video_id": video_id,
                "title": "Wrong Title",
                "description": "Wrong Description",
                "tags": ["wrong"],
                "category_id": "21",
                "privacy_status": "public",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "public",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Expected Title",
            expected_description="Expected Description",
            expected_tags=["gaming", "arma"],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_BLOCKED_MISMATCH"
        # Should detect multiple mismatches
        assert len(result["metadata_mismatches"]) >= 4
        fields = {m["field"] for m in result["metadata_mismatches"]}
        assert fields == {"title", "description", "tags", "category_id"}

        # CRITICAL (ERR-WS08-002): metadata mismatches must NEVER result in
        # the video being made public.
        youtube_client_mock.update_video_privacy.assert_not_called()

    # ========================================================================
    # TEST (ERR-WS08-002 REGRESSION PROOF): MISMATCH MUST BLOCK BEFORE
    # set_public/update_video_privacy IS EVER CALLED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_metadata_mismatch_blocks_before_set_public_is_ever_called(
        self, use_case, youtube_client_mock
    ):
        """Regression proof for ERR-WS08-002.

        Given a metadata mismatch, update_video_privacy (the method that makes
        a video public on YouTube) must NEVER be invoked — no matter what
        privacy status is eventually reported. The bug this guards against:
        the use case used to call _set_final_privacy() UNCONDITIONALLY before
        mismatches were ever checked, so a video could go public despite
        having the wrong title/description/tags/category.
        """
        video_id = "test_video_regression_001"

        # Only ONE get_remote call should ever happen: mismatches are detected
        # from the pre-state alone, before any second GET or privacy write.
        youtube_client_mock.get_video_details.return_value = {
            "video_id": video_id,
            "title": "Wrong Title On YouTube",  # Mismatch!
            "description": "Correct Description",
            "tags": ["gaming"],
            "category_id": "20",
            "privacy_status": "private",
            "published_at": "2026-01-01T00:00:00Z",
            "thumbnails": {},
        }
        youtube_client_mock.get_video_status.return_value = {
            "privacy_status": "private",
            "upload_status": "processed",
            "processing_status": "succeeded",
        }

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Correct Title",
            expected_description="Correct Description",
            expected_tags=["gaming"],
            expected_category_id="20",
            final_privacy_status="public",
        )

        # The mismatch must block the transition entirely.
        assert result["status"] == "VERIFICATION_BLOCKED_MISMATCH"
        assert len(result["metadata_mismatches"]) > 0
        assert result["privacy_verified"] is False

        # THE CRITICAL ASSERTION: set_public / update_video_privacy is never
        # invoked when a mismatch is present.
        youtube_client_mock.update_video_privacy.assert_not_called()

    # ========================================================================
    # TEST (ERR-WS08-003 REGRESSION PROOF): FAILED PRIVACY READBACK TRIGGERS
    # ROLLBACK INSTEAD OF BEING SILENTLY IGNORED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_privacy_readback_false_triggers_rollback(self, use_case, youtube_client_mock):
        """Regression proof for ERR-WS08-003.

        When update_video_privacy() succeeds (no exception) but the
        subsequent GET readback shows the privacy status did NOT change to
        the expected value, the use case must actively call
        _attempt_rollback() (i.e. set the video back to private) instead of
        silently returning rollback_status="NOT_REQUIRED".
        """
        video_id = "test_video_regression_002"

        youtube_client_mock.get_video_details.side_effect = [
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
            # Post-state readback: privacy_status is STILL "private" even
            # though update_video_privacy did not raise an exception.
            {
                "video_id": video_id,
                "title": "Title",
                "description": "Desc",
                "tags": [],
                "category_id": "20",
                "privacy_status": "private",
                "published_at": "2026-01-01T00:00:00Z",
                "thumbnails": {},
            },
        ]

        youtube_client_mock.get_video_status.side_effect = [
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
            # Status check performed by _attempt_rollback() to confirm rollback
            {
                "privacy_status": "private",
                "upload_status": "processed",
                "processing_status": "succeeded",
            },
        ]

        # update_video_privacy does NOT raise — it just silently fails to take
        # effect (this is exactly the scenario the old code ignored).
        youtube_client_mock.update_video_privacy.return_value = {"id": video_id}

        result = await use_case.execute(
            video_id=video_id,
            expected_title="Title",
            expected_description="Desc",
            expected_tags=[],
            expected_category_id="20",
            final_privacy_status="public",
        )

        assert result["status"] == "VERIFICATION_FAILED_PRIVACY_MISMATCH"
        assert result["privacy_verified"] is False

        # THE CRITICAL ASSERTION: rollback must be actively attempted, not
        # silently skipped as "NOT_REQUIRED".
        assert result["rollback_status"] == "ROLLBACK_SUCCESS"

        # update_video_privacy must be called exactly twice: once to attempt
        # the public transition, and once by _attempt_rollback() to revert to
        # private.
        assert youtube_client_mock.update_video_privacy.call_count == 2
        rollback_call = youtube_client_mock.update_video_privacy.call_args_list[-1]
        assert (
            rollback_call.args[1] == "private"
            or rollback_call.kwargs.get("privacy_status") == "private"
        )
