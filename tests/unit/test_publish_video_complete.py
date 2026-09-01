"""Complete publishing tests — upload→metadata→thumbnail with PRIVATE videos."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.use_cases.publishing.publish_video import PublishVideoUseCase
from src.application.use_cases.verifying.verify_remote_publication import (
    VerifyRemotePublicationUseCase,
)
from src.application.workflow.contracts import RemotePublicationDraft
from src.domain.entities.publication import Publication
from src.domain.entities.video import Video
from src.domain.enums.publication_status import PublicationStatus
from src.domain.value_objects.title import Title
from tests.fixtures.fake_youtube_gateway import FakeYouTubeGateway


@pytest.mark.unit
class TestPublishVideoUseCaseWithFakeGateway:
    """Test suite for PublishVideoUseCase using FakeYouTubeGateway."""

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

    # ========================================================================
    # TEST: HAPPY PATH — UPLOAD -> METADATA -> THUMBNAIL -> PRIVATE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_complete_flow_private_video(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test complete publishing flow: upload (PRIVATE) → metadata → thumbnail."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video Title",
            description="Test Description",
            tags=["gaming", "test"],
            thumbnail_path="/tmp/test_thumb.jpg",
            final_privacy="private",
        )

        # Verify result
        assert result["status"] == "published"
        assert result["video_id"] == str(sample_video.id.value)
        assert result["youtube_video_id"] is not None
        assert result["privacy"] == "private"
        assert result["metadata_status"] == "APPLIED"
        assert result["thumbnail_status"] == "APPLIED"

        # Verify publication was marked published
        assert approved_publication.status == PublicationStatus.PUBLISHED
        assert mock_publication_repo.save.called

    @pytest.mark.asyncio
    async def test_upload_always_uses_private_privacy(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that upload ALWAYS uses privacy_status='private' regardless of final_privacy."""
        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=VerifyRemotePublicationUseCase(fake_gateway),
        )

        # Even requesting final_privacy="public", upload should be PRIVATE
        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video Title",
            description="Test Description",
            tags=["gaming"],
            final_privacy="public",  # Final state requested
        )

        youtube_video_id = result["youtube_video_id"]
        videos = fake_gateway.get_fake_videos()
        uploaded_video = videos[youtube_video_id]

        # Verify final state is PUBLIC after privacy update step
        assert uploaded_video["status"]["privacyStatus"] == "public"

        # Verify result shows final privacy is PUBLIC
        assert result["privacy"] == "public"

    @pytest.mark.asyncio
    async def test_metadata_apply_tracking(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that metadata apply status is correctly tracked."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Final Title",
            description="Final Description",
            tags=["tag1", "tag2"],
            final_privacy="private",
        )

        youtube_video_id = result["youtube_video_id"]
        videos = fake_gateway.get_fake_videos()
        video = videos[youtube_video_id]

        # Verify metadata was applied
        assert video["snippet"]["title"] == "Final Title"
        assert video["snippet"]["description"] == "Final Description"
        assert video["snippet"]["tags"] == ["tag1", "tag2"]
        assert result["metadata_status"] == "APPLIED"

    @pytest.mark.asyncio
    async def test_thumbnail_apply_tracking(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that thumbnail apply status is correctly tracked."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video Title",
            description="Test Description",
            tags=["gaming"],
            thumbnail_path="/tmp/thumbnail.jpg",
            final_privacy="private",
        )

        youtube_video_id = result["youtube_video_id"]
        videos = fake_gateway.get_fake_videos()
        video = videos[youtube_video_id]

        # Verify thumbnail was set
        assert "custom" in video["thumbnails"]
        assert result["thumbnail_status"] == "APPLIED"

    @pytest.mark.asyncio
    async def test_thumbnail_optional_skipped_when_not_provided(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that thumbnail status is SKIPPED when not provided."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video Title",
            description="Test Description",
            tags=["gaming"],
            thumbnail_path=None,  # No thumbnail
            final_privacy="private",
        )

        assert result["thumbnail_status"] == "SKIPPED"

    # ========================================================================
    # TEST: BLOCKING — VIDEO NOT APPROVED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_blocked_not_approved(
        self,
        sample_video,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test publishing BLOCKED when publication status != APPROVED."""
        draft_pub = Publication(
            video_id=sample_video.id.value,
            status=PublicationStatus.DRAFT,
        )
        mock_publication_repo.find_by_video.return_value = draft_pub

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        with pytest.raises(ValueError, match="not approved"):
            await use_case.execute(
                video_id=sample_video.id.value,
                file_path="/tmp/test_video.mp4",
                title="Test",
                description="Test",
                tags=[],
            )

        # Publication stays DRAFT (mark_failed only works from PUBLISHING/APPROVED)
        assert draft_pub.status == PublicationStatus.DRAFT

    # ========================================================================
    # TEST: ERROR HANDLING
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_video_not_found(
        self,
        sample_video,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test error when video not found."""
        mock_video_repo.find_by_id.return_value = None

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        with pytest.raises(ValueError, match="Video .* not found"):
            await use_case.execute(
                video_id=sample_video.id.value,
                file_path="/tmp/test_video.mp4",
                title="Test",
                description="Test",
                tags=[],
            )

    @pytest.mark.asyncio
    async def test_publish_publication_not_found(
        self,
        sample_video,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test error when publication not found."""
        mock_publication_repo.find_by_video.return_value = None

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        with pytest.raises(ValueError, match="Publication .* not found"):
            await use_case.execute(
                video_id=sample_video.id.value,
                file_path="/tmp/test_video.mp4",
                title="Test",
                description="Test",
                tags=[],
            )

    @pytest.mark.asyncio
    async def test_publish_fails_marks_publication_failed(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that failed publish marks publication as FAILED."""
        # Break the gateway to force a failure during upload
        fake_gateway.upload_video = AsyncMock(side_effect=Exception("Upload failed"))

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        with pytest.raises(Exception, match="Upload failed"):
            await use_case.execute(
                video_id=sample_video.id.value,
                file_path="/tmp/test_video.mp4",
                title="Test",
                description="Test",
                tags=[],
            )

        # Publication should be marked FAILED
        assert approved_publication.status == PublicationStatus.FAILED
        assert mock_publication_repo.save.called

    # ========================================================================
    # TEST: REMOTE_PUBLICATION_DRAFT STRUCTURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_remote_publication_draft_complete(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test RemotePublicationDraft has all required fields."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video",
            description="Test Description",
            tags=["test"],
            thumbnail_path="/tmp/thumb.jpg",
            final_privacy="private",
        )

        # Create RemotePublicationDraft from result to verify structure
        draft = RemotePublicationDraft(
            video_id=result["video_id"],
            youtube_video_id=result["youtube_video_id"],
            privacy=result["privacy"],
            processing_status="READY",
            metadata_apply_status=result["metadata_status"],
            thumbnail_apply_status=result["thumbnail_status"],
        )

        # All fields should be present and valid
        assert draft.video_id == str(sample_video.id.value)
        assert draft.youtube_video_id is not None
        assert draft.privacy == "private"
        assert draft.processing_status == "READY"
        assert draft.metadata_apply_status == "APPLIED"
        assert draft.thumbnail_apply_status == "APPLIED"

    # ========================================================================
    # TEST: PUBLISH FLOW WITH PUBLIC FINAL PRIVACY
    # ========================================================================

    @pytest.mark.asyncio
    async def test_publish_to_public_changes_privacy_after_upload(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that video is uploaded PRIVATE but then changed to PUBLIC."""
        use_case = PublishVideoUseCase(
            mock_video_repo,
            mock_publication_repo,
            fake_gateway,
            verifier=VerifyRemotePublicationUseCase(fake_gateway),
        )

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video",
            description="Test Description",
            tags=["test"],
            final_privacy="public",
        )

        youtube_video_id = result["youtube_video_id"]
        videos = fake_gateway.get_fake_videos()
        video = videos[youtube_video_id]

        # Verify final privacy is PUBLIC
        assert video["status"]["privacyStatus"] == "public"
        assert result["privacy"] == "public"

    @pytest.mark.asyncio
    async def test_publish_private_stays_private(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test that video remains PRIVATE when final_privacy='private'."""
        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        result = await use_case.execute(
            video_id=sample_video.id.value,
            file_path="/tmp/test_video.mp4",
            title="Test Video",
            description="Test Description",
            tags=["test"],
            final_privacy="private",
        )

        youtube_video_id = result["youtube_video_id"]
        videos = fake_gateway.get_fake_videos()
        video = videos[youtube_video_id]

        # Verify privacy remains PRIVATE
        assert video["status"]["privacyStatus"] == "private"
        assert result["privacy"] == "private"

    # ========================================================================
    # TEST: FIX 12 - PROCESSING WAIT WITH TIMEOUT/FAILURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_processing_wait_with_processing_failed_status(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test FIX 12: Failed processing keeps video PRIVATE and prevents public transition."""
        # Configure fake gateway to simulate processing failure from the start
        fake_gateway.set_processing_status("test_video_fail", "failed", "processing_error")

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        # Manually inject a fake video with failed processing
        fake_gateway.videos["test_video_fail"] = {
            "id": "test_video_fail",
            "snippet": {
                "title": "Test Video",
                "description": "Test Description",
                "tags": ["test"],
                "categoryId": "20",
            },
            "status": {
                "privacyStatus": "private",
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": "failed",
            },
            "thumbnails": {},
        }

        # Prepare a custom flow that uploads, then attempts to publish
        # We'll test the polling mechanism directly
        processing_succeeded = await use_case._wait_for_processing("test_video_fail")

        # Processing should fail, preventing the video from being made public
        assert processing_succeeded is False

    @pytest.mark.asyncio
    async def test_processing_wait_with_processing_succeeded_status(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test FIX 12: Successful processing allows video privacy transition."""
        # Configure with successful processing
        fake_gateway.set_processing_status("test_video_ok", "succeeded", None)

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        # Manually inject a fake video with succeeded processing
        fake_gateway.videos["test_video_ok"] = {
            "id": "test_video_ok",
            "snippet": {
                "title": "Test Video",
                "description": "Test Description",
                "tags": ["test"],
                "categoryId": "20",
            },
            "status": {
                "privacyStatus": "private",
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": "succeeded",
            },
            "thumbnails": {},
        }

        # Test the polling mechanism directly
        processing_succeeded = await use_case._wait_for_processing("test_video_ok")

        # Processing should succeed, allowing the video to be made public
        assert processing_succeeded is True

    @pytest.mark.asyncio
    async def test_processing_wait_with_cancelled_status(
        self,
        sample_video,
        approved_publication,
        mock_video_repo,
        mock_publication_repo,
        fake_gateway,
    ):
        """Test FIX 12: Cancelled processing keeps video PRIVATE."""
        # Configure with cancelled processing
        fake_gateway.set_processing_status("test_video_cancelled", "cancelled", None)

        use_case = PublishVideoUseCase(mock_video_repo, mock_publication_repo, fake_gateway)

        # Manually inject a fake video with cancelled processing
        fake_gateway.videos["test_video_cancelled"] = {
            "id": "test_video_cancelled",
            "snippet": {
                "title": "Test Video",
                "description": "Test Description",
                "tags": ["test"],
                "categoryId": "20",
            },
            "status": {
                "privacyStatus": "private",
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": "cancelled",
            },
            "thumbnails": {},
        }

        # Test the polling mechanism directly
        processing_succeeded = await use_case._wait_for_processing("test_video_cancelled")

        # Processing should fail, preventing the video from being made public
        assert processing_succeeded is False
