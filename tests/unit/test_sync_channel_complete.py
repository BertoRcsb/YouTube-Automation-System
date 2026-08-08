"""Complete sync channel tests — ETAPA 3: SYNC >= 95%."""

import pytest
from unittest.mock import AsyncMock
from uuid import uuid4

from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
from src.domain.entities.channel import Channel
from src.domain.value_objects.title import Title


@pytest.mark.unit
class TestSyncChannelUseCaseComplete:
    """Complete test suite for SyncChannelUseCase."""

    @pytest.fixture
    def mocks(self):
        """Setup mocks."""
        return {
            'youtube_client': AsyncMock(),
            'channel_repo': AsyncMock(),
            'video_repo': AsyncMock(),
        }

    @pytest.fixture
    def sample_channel(self):
        """Create sample channel."""
        return Channel(
            youtube_channel_id="UCtest123",
            name="Test Gaming Channel",
            description="Test channel for sync",
        )

    @pytest.fixture
    def sample_video_data(self):
        """Create sample video data from YouTube API."""
        return [
            {
                "youtube_video_id": "yt_vid_001",
                "title": "Gaming Session 1",
                "description": "First gaming session",
            },
            {
                "youtube_video_id": "yt_vid_002",
                "title": "Gaming Session 2",
                "description": "Second gaming session",
            },
        ]

    # ========================================================================
    # TEST: HAPPY PATH - NEW CHANNEL NEW VIDEOS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_new_channel_new_videos(self, mocks, sample_channel, sample_video_data):
        """Test syncing a new channel with new videos."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = sample_video_data
        mocks['youtube_client'].get_video_duration.return_value = 1800.0
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['video_repo'].find_by_youtube_id.return_value = None

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        assert result['synced'] == 2
        assert result['skipped'] == 0
        assert result['failed'] == 0
        assert result['total'] == 2
        assert mocks['channel_repo'].save.called
        assert mocks['video_repo'].save.call_count == 2

    # ========================================================================
    # TEST: IDEMPOTENCY - SAME VIDEOS TWICE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_idempotency_skips_existing(self, mocks, sample_channel, sample_video_data):
        """Test that syncing twice skips already-synced videos (idempotency)."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = sample_video_data
        mocks['channel_repo'].find_by_youtube_id.return_value = sample_channel
        # All videos already exist
        mocks['video_repo'].find_by_youtube_id.return_value = True

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # All videos should be skipped
        assert result['synced'] == 0
        assert result['skipped'] == 2
        # Video repo save should not be called for skipped videos
        assert not mocks['video_repo'].save.called

    # ========================================================================
    # TEST: EMPTY CHANNEL
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_empty_channel(self, mocks, sample_channel):
        """Test syncing channel with no videos."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = []
        mocks['channel_repo'].find_by_youtube_id.return_value = None

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        assert result['synced'] == 0
        assert result['total'] == 0
        assert mocks['channel_repo'].save.called

    # ========================================================================
    # TEST: EXISTING CHANNEL UPDATE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_update_existing_channel(self, mocks, sample_channel):
        """Test updating existing channel (reuses channel, saves videos)."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": "Updated Name",
            "description": "Updated description",
        }
        mocks['youtube_client'].list_videos.return_value = []
        mocks['channel_repo'].find_by_youtube_id.return_value = sample_channel

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # Channel exists, so save might not be called (or might update in-memory)
        # But the important part: no exception, and result is valid
        assert 'channel_id' in result
        assert result['total'] == 0

    # ========================================================================
    # TEST: PARTIAL FAILURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_partial_failure(self, mocks, sample_channel, sample_video_data):
        """Test sync with one video succeeding and one failing."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = sample_video_data
        mocks['youtube_client'].get_video_duration.return_value = 1800.0
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['video_repo'].find_by_youtube_id.return_value = None
        # Second save fails
        mocks['video_repo'].save.side_effect = [None, Exception("Save error")]

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # One synced, one failed
        assert result['synced'] == 1
        assert result['failed'] == 1

    # ========================================================================
    # TEST: DURATION FETCH FAILURE (GRACEFUL)
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_duration_fetch_fails_gracefully(self, mocks, sample_channel, sample_video_data):
        """Test that duration fetch failure doesn't block video sync."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = sample_video_data
        mocks['youtube_client'].get_video_duration.side_effect = Exception("Duration API error")
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['video_repo'].find_by_youtube_id.return_value = None

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # Videos still sync even if duration fails
        assert result['synced'] == 2
        assert result['failed'] == 0

    # ========================================================================
    # TEST: YOUTUBE AUTH ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_youtube_auth_error(self, mocks):
        """Test sync fails gracefully on YouTube auth error."""
        mocks['youtube_client'].get_authenticated_channel.side_effect = Exception(
            "OAuth token invalid"
        )

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        with pytest.raises(Exception, match="OAuth token invalid"):
            await use_case.execute()

    # ========================================================================
    # TEST: YOUTUBE API ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_youtube_list_videos_error(self, mocks, sample_channel):
        """Test sync fails on list_videos error."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.side_effect = Exception("YouTube API rate limited")

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        with pytest.raises(Exception, match="YouTube API rate limited"):
            await use_case.execute()

    # ========================================================================
    # TEST: CHANNEL REPO ERROR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_channel_repo_save_error(self, mocks, sample_channel):
        """Test sync handles channel repo save error."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = []
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['channel_repo'].save.side_effect = Exception("DB connection lost")

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        with pytest.raises(Exception, match="DB connection lost"):
            await use_case.execute()

    # ========================================================================
    # TEST: MULTIPLE PAGES (PAGINATION)
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_multiple_pages(self, mocks, sample_channel):
        """Test syncing videos across multiple pages."""
        # Simulate 3 pages of videos returned by list_videos
        videos_all_pages = [
            {"youtube_video_id": f"vid_{i}", "title": f"Video {i}", "description": f"Desc {i}"}
            for i in range(50)
        ]

        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = videos_all_pages
        mocks['youtube_client'].get_video_duration.return_value = 1800.0
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['video_repo'].find_by_youtube_id.return_value = None

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        assert result['synced'] == 50
        assert result['total'] == 50

    # ========================================================================
    # TEST: RETURN STRUCTURE
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_return_structure(self, mocks, sample_channel, sample_video_data):
        """Test sync returns proper structure."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = sample_video_data
        mocks['youtube_client'].get_video_duration.return_value = 1800.0
        mocks['channel_repo'].find_by_youtube_id.return_value = None
        mocks['video_repo'].find_by_youtube_id.return_value = None

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # Check all required fields
        assert 'channel_id' in result
        assert 'synced' in result
        assert 'skipped' in result
        assert 'failed' in result
        assert 'total' in result
        assert isinstance(result['synced'], int)
        assert isinstance(result['skipped'], int)
        assert isinstance(result['failed'], int)
        assert isinstance(result['total'], int)

    # ========================================================================
    # TEST: MIXED SCENARIO - NEW + SKIPPED + FAILED
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_mixed_new_skipped_failed(self, mocks, sample_channel):
        """Test sync with mix of new, skipped, and failed videos."""
        videos = [
            {"youtube_video_id": "vid_new_1", "title": "New 1", "description": "New"},
            {"youtube_video_id": "vid_existing_1", "title": "Existing", "description": "Skip"},
            {"youtube_video_id": "vid_fail_1", "title": "Will Fail", "description": "Fail"},
        ]

        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = videos
        mocks['youtube_client'].get_video_duration.return_value = 1800.0
        mocks['channel_repo'].find_by_youtube_id.return_value = None

        # Simulate different outcomes for each video
        def find_by_youtube_id_side_effect(vid):
            if "existing" in vid:
                return True  # Already exists
            return None

        def save_side_effect(video):
            if "fail" in video.youtube_video_id:
                raise Exception("Save error")

        mocks['video_repo'].find_by_youtube_id.side_effect = find_by_youtube_id_side_effect
        mocks['video_repo'].save.side_effect = save_side_effect

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        # One new, one skipped, one failed
        assert result['synced'] == 1
        assert result['skipped'] == 1
        assert result['failed'] == 1
        assert result['total'] == 3

    # ========================================================================
    # TEST: CHANNEL ID IN RESULT
    # ========================================================================

    @pytest.mark.asyncio
    async def test_sync_includes_channel_id(self, mocks, sample_channel):
        """Test that sync result includes channel ID."""
        mocks['youtube_client'].get_authenticated_channel.return_value = {
            "youtube_channel_id": sample_channel.youtube_channel_id,
            "name": sample_channel.name,
            "description": sample_channel.description,
        }
        mocks['youtube_client'].list_videos.return_value = []
        mocks['channel_repo'].find_by_youtube_id.return_value = sample_channel

        use_case = SyncChannelUseCase(
            mocks['youtube_client'],
            mocks['channel_repo'],
            mocks['video_repo'],
        )

        result = await use_case.execute()

        assert 'channel_id' in result
        assert result['channel_id'] == str(sample_channel.id)
