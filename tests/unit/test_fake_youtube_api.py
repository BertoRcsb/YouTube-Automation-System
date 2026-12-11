"""Tests for FakeYouTubeApi.

Covers idempotency, processing delays, metadata merging, and error handling.
"""

import pytest

from tests.fakes.fake_youtube_api import FakeYouTubeApi


class TestFakeYouTubeApiBasics:
    """Test basic video insertion and retrieval."""

    def test_insert_private_video_creates_11_char_id(self):
        """Inserting a video creates a valid 11-character video ID."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test Video"},
            source_sha256="abc123def456abc123def456abc12345",
        )

        assert isinstance(video_id, str)
        assert len(video_id) == 11
        assert video_id.isalnum()

    def test_insert_creates_private_video(self):
        """Inserted videos start with privacy_status='private'."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )
        video = api.get_video(video_id)

        assert video["privacy_status"] == "private"

    def test_get_video_returns_shallow_copy(self):
        """get_video returns a copy, not internal reference."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        video1 = api.get_video(video_id)
        video2 = api.get_video(video_id)

        # Both should be equal but different objects
        assert video1 == video2
        assert video1 is not video2


class TestFakeYouTubeApiIdempotency:
    """Test idempotent video insertion (same source_sha256 returns same ID)."""

    def test_insert_same_source_twice_returns_same_id(self):
        """Inserting twice with the same source_sha256 returns the same video_id."""
        api = FakeYouTubeApi(channel_id="test_channel")

        source_sha256 = "identical_source_hash"

        video_id_1 = api.insert_private_video(
            metadata={"title": "Test 1"},
            source_sha256=source_sha256,
        )
        video_id_2 = api.insert_private_video(
            metadata={"title": "Test 2"},  # Different metadata
            source_sha256=source_sha256,   # Same source
        )

        assert video_id_1 == video_id_2

    def test_insert_different_sources_creates_different_ids(self):
        """Inserting with different source_sha256 creates different IDs."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id_1 = api.insert_private_video(
            metadata={"title": "Test 1"},
            source_sha256="source1",
        )
        video_id_2 = api.insert_private_video(
            metadata={"title": "Test 2"},
            source_sha256="source2",
        )

        assert video_id_1 != video_id_2


class TestFakeYouTubeApiErrors:
    """Test error handling for missing videos."""

    def test_get_video_nonexistent_raises_keyerror(self):
        """Calling get_video with nonexistent ID raises KeyError."""
        api = FakeYouTubeApi(channel_id="test_channel")

        with pytest.raises(KeyError):
            api.get_video("nonexistent_id")

    def test_update_metadata_nonexistent_raises_keyerror(self):
        """Calling update_metadata on nonexistent video raises KeyError."""
        api = FakeYouTubeApi(channel_id="test_channel")

        with pytest.raises(KeyError):
            api.update_metadata("nonexistent_id", metadata={"title": "New"})

    def test_set_thumbnail_nonexistent_raises_keyerror(self):
        """Calling set_thumbnail on nonexistent video raises KeyError."""
        api = FakeYouTubeApi(channel_id="test_channel")

        with pytest.raises(KeyError):
            api.set_thumbnail("nonexistent_id", thumbnail_sha256="abc123")

    def test_schedule_publish_nonexistent_raises_keyerror(self):
        """Calling schedule_publish on nonexistent video raises KeyError."""
        api = FakeYouTubeApi(channel_id="test_channel")

        with pytest.raises(KeyError):
            api.schedule_publish("nonexistent_id", publish_at_utc="2026-11-11T12:00:00Z")

    def test_get_video_status_nonexistent_raises_keyerror(self):
        """Calling get_video_status on nonexistent video raises KeyError."""
        api = FakeYouTubeApi(channel_id="test_channel")

        with pytest.raises(KeyError):
            api.get_video_status("nonexistent_id")


class TestFakeYouTubeApiMetadata:
    """Test metadata operations."""

    def test_update_metadata_merges_preserving_old_keys(self):
        """update_metadata merges new fields while preserving untouched fields."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Original Title", "description": "Original Desc"},
            source_sha256="sha1",
        )

        # Update only title
        api.update_metadata(video_id, metadata={"title": "New Title"})

        video = api.get_video(video_id)
        assert video["metadata"]["title"] == "New Title"
        assert video["metadata"]["description"] == "Original Desc"

    def test_update_metadata_adds_new_keys(self):
        """update_metadata can add new metadata keys."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Title"},
            source_sha256="sha1",
        )

        api.update_metadata(video_id, metadata={"tags": ["tag1", "tag2"]})

        video = api.get_video(video_id)
        assert video["metadata"]["tags"] == ["tag1", "tag2"]
        assert video["metadata"]["title"] == "Title"

    def test_update_metadata_overwrites_existing_keys(self):
        """update_metadata overwrites existing keys with new values."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Original"},
            source_sha256="sha1",
        )

        api.update_metadata(video_id, metadata={"title": "Overwritten"})

        video = api.get_video(video_id)
        assert video["metadata"]["title"] == "Overwritten"


class TestFakeYouTubeApiThumbnail:
    """Test thumbnail operations."""

    def test_set_thumbnail_stores_hash(self):
        """set_thumbnail stores the thumbnail SHA256 hash."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        thumbnail_sha = "thumbnail_hash_12345"
        api.set_thumbnail(video_id, thumbnail_sha256=thumbnail_sha)

        video = api.get_video(video_id)
        assert video["thumbnail_sha256"] == thumbnail_sha

    def test_set_thumbnail_initial_state_is_none(self):
        """Newly inserted videos have thumbnail_sha256=None."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        video = api.get_video(video_id)
        assert video["thumbnail_sha256"] is None


class TestFakeYouTubeApiPublishing:
    """Test publishing/scheduling operations."""

    def test_schedule_publish_stores_timestamp(self):
        """schedule_publish stores the scheduled publish time."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        publish_time = "2026-11-15T20:00:00Z"
        api.schedule_publish(video_id, publish_at_utc=publish_time)

        video = api.get_video(video_id)
        assert video["scheduled_publish_at_utc"] == publish_time

    def test_schedule_publish_keeps_private_status(self):
        """schedule_publish keeps video privacy_status as 'private'."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        api.schedule_publish(video_id, publish_at_utc="2026-11-15T20:00:00Z")

        video = api.get_video(video_id)
        assert video["privacy_status"] == "private"

    def test_schedule_publish_public_video_raises_runtime_error(self):
        """schedule_publish raises RuntimeError if video is already public."""
        api = FakeYouTubeApi(channel_id="test_channel")

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        # Manually set to public (simulating a video that's already published)
        api._videos[video_id]["privacy_status"] = "public"

        with pytest.raises(RuntimeError, match="cannot schedule a video that is already public"):
            api.schedule_publish(video_id, publish_at_utc="2026-11-15T20:00:00Z")


class TestFakeYouTubeApiProcessingStatus:
    """Test video processing status tracking."""

    def test_get_video_status_returns_processing_for_initial_calls(self):
        """get_video_status returns 'processing' for first N calls."""
        api = FakeYouTubeApi(
            channel_id="test_channel",
            processing_delay_calls=2,
            fail_processing=False,
        )

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        # First call: processing
        assert api.get_video_status(video_id) == "processing"
        # Second call: still processing
        assert api.get_video_status(video_id) == "processing"
        # Third call: succeeded
        assert api.get_video_status(video_id) == "succeeded"

    def test_get_video_status_no_delay_returns_succeeded_immediately(self):
        """With processing_delay_calls=0, status is 'succeeded' on first call."""
        api = FakeYouTubeApi(
            channel_id="test_channel",
            processing_delay_calls=0,
            fail_processing=False,
        )

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        assert api.get_video_status(video_id) == "succeeded"

    def test_get_video_status_fail_processing_returns_failed(self):
        """With fail_processing=True, status eventually returns 'failed'."""
        api = FakeYouTubeApi(
            channel_id="test_channel",
            processing_delay_calls=1,
            fail_processing=True,
        )

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        # First call: processing
        assert api.get_video_status(video_id) == "processing"
        # Second call and beyond: failed
        assert api.get_video_status(video_id) == "failed"
        assert api.get_video_status(video_id) == "failed"

    def test_get_video_status_increments_call_count(self):
        """Each call to get_video_status increments the internal counter."""
        api = FakeYouTubeApi(
            channel_id="test_channel",
            processing_delay_calls=5,
        )

        video_id = api.insert_private_video(
            metadata={"title": "Test"},
            source_sha256="sha1",
        )

        video = api.get_video(video_id)
        assert video["call_count_status"] == 0

        api.get_video_status(video_id)
        video = api.get_video(video_id)
        assert video["call_count_status"] == 1

        api.get_video_status(video_id)
        video = api.get_video(video_id)
        assert video["call_count_status"] == 2


class TestFakeYouTubeApiChannelId:
    """Test channel ID tracking."""

    def test_authenticated_channel_id_returns_stored_channel_id(self):
        """authenticated_channel_id returns the channel_id from init."""
        channel_id = "UCtest123channel456"
        api = FakeYouTubeApi(channel_id=channel_id)

        assert api.authenticated_channel_id() == channel_id

    def test_different_instances_have_different_channels(self):
        """Different FakeYouTubeApi instances can represent different channels."""
        api1 = FakeYouTubeApi(channel_id="channel1")
        api2 = FakeYouTubeApi(channel_id="channel2")

        assert api1.authenticated_channel_id() != api2.authenticated_channel_id()
