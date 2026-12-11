"""Fake YouTube API for testing purposes.

Deterministic, in-memory implementation of YouTube API methods
used in the publication gateway (T07). Never makes network calls.
"""

import uuid
from copy import copy


class FakeYouTubeApi:
    """Deterministic fake YouTube API for testing.

    Simulates YouTube video operations in memory with:
    - Idempotent uploads (same source_sha256 returns same video_id)
    - Async processing status (configurable processing delay)
    - Metadata merge on updates
    - Thumbnail storage
    - Publishing workflow (schedule, privacy status, etc.)
    """

    def __init__(
        self,
        *,
        channel_id: str,
        processing_delay_calls: int = 0,
        fail_processing: bool = False,
    ):
        """Initialize fake YouTube API.

        Args:
            channel_id: The authenticated channel ID this instance simulates.
            processing_delay_calls: Number of get_video_status calls that return
                "processing" before returning final status (simulates async processing).
            fail_processing: If True, processing always fails instead of succeeding.
        """
        self.channel_id = channel_id
        self.processing_delay_calls = processing_delay_calls
        self.fail_processing = fail_processing

        # Internal storage: video_id -> {metadata, privacy_status, thumbnail_sha256, processing_status, call_count_status}
        self._videos: dict[str, dict] = {}
        # Track source_sha256 to video_id for idempotency
        self._sha256_to_video_id: dict[str, str] = {}
        self._pending_thumbnail_paths: dict[str, str] = {}
        self._playlists: dict[str, set[str]] = {}

    def authenticated_channel_id(self) -> str:
        """Return the authenticated channel ID."""
        return self.channel_id

    def insert_private_video(self, *, metadata: dict, source_sha256: str) -> str:
        """Insert a private video, or return existing ID if idempotent duplicate.

        Args:
            metadata: Video metadata dict (title, description, tags, etc).
            source_sha256: SHA256 hash of the source file.

        Returns:
            The video_id (new or existing if same source_sha256).
        """
        # Check idempotency: if we've seen this source before, return existing ID
        if source_sha256 in self._sha256_to_video_id:
            return self._sha256_to_video_id[source_sha256]

        # Generate new video ID (11 alphanumeric chars)
        video_id = uuid.uuid4().hex[:11]

        # Store video with initial state
        self._videos[video_id] = {
            "metadata": copy(metadata),  # shallow copy to isolate internal state
            "privacy_status": "private",
            "thumbnail_sha256": None,
            "processing_status": "pending",
            "call_count_status": 0,
            "scheduled_publish_at_utc": None,
            "source_sha256": source_sha256,
        }

        # Track by source_sha256 for idempotency
        self._sha256_to_video_id[source_sha256] = video_id

        return video_id

    def get_video(self, video_id: str) -> dict:
        """Get video data (returns a shallow copy, not internal reference).

        Args:
            video_id: The video ID to fetch.

        Returns:
            A shallow copy of the video dict.

        Raises:
            KeyError: If video_id doesn't exist.
        """
        if video_id not in self._videos:
            raise KeyError(f"Video {video_id} not found")

        # Return a shallow copy to simulate GET from remote API
        return copy(self._videos[video_id])

    def stage_thumbnail(self, video_id: str, image_path: str) -> None:
        self._pending_thumbnail_paths[video_id] = image_path

    def update_metadata(self, video_id: str, *, metadata: dict) -> None:
        """Update video metadata with shallow merge.

        Preserves existing metadata keys not in the update dict.
        Simulates YouTube's requirement to GET before partial update.

        Args:
            video_id: The video ID to update.
            metadata: New/updated metadata fields.

        Raises:
            KeyError: If video_id doesn't exist.
        """
        if video_id not in self._videos:
            raise KeyError(f"Video {video_id} not found")

        # Shallow merge: update existing metadata with new values
        self._videos[video_id]["metadata"].update(metadata)

    def set_thumbnail(self, video_id: str, *, thumbnail_sha256: str) -> None:
        """Set the thumbnail hash for a video.

        Args:
            video_id: The video ID.
            thumbnail_sha256: SHA256 hash of the thumbnail image.

        Raises:
            KeyError: If video_id doesn't exist.
        """
        if video_id not in self._videos:
            raise KeyError(f"Video {video_id} not found")

        self._videos[video_id]["thumbnail_sha256"] = thumbnail_sha256
        url = f"https://thumbnail.invalid/{thumbnail_sha256}"
        self._videos[video_id]["thumbnail_remote_urls"] = [url]
        self._videos[video_id]["thumbnail_set_remote_urls"] = [url]

    def schedule_publish(self, video_id: str, *, publish_at_utc: str) -> None:
        """Schedule a video for publication at a specific UTC time.

        Video must be private and never-published to schedule.

        Args:
            video_id: The video ID.
            publish_at_utc: ISO 8601 UTC datetime for publication.

        Raises:
            KeyError: If video_id doesn't exist.
            RuntimeError: If video is already public.
        """
        if video_id not in self._videos:
            raise KeyError(f"Video {video_id} not found")

        video = self._videos[video_id]
        if video["privacy_status"] == "public":
            raise RuntimeError("cannot schedule a video that is already public")

        # Store scheduled publish time and ensure video remains private
        video["scheduled_publish_at_utc"] = publish_at_utc
        video["privacy_status"] = "private"

    def set_privacy(self, video_id: str, *, privacy_status: str) -> None:
        if privacy_status not in {"private", "unlisted", "public"}:
            raise ValueError(f"invalid privacy status: {privacy_status}")
        self._videos[video_id]["privacy_status"] = privacy_status

    def add_to_playlist(self, playlist_id: str, video_id: str) -> None:
        self._playlists.setdefault(playlist_id, set()).add(video_id)

    def video_in_playlist(self, playlist_id: str, video_id: str) -> bool:
        return video_id in self._playlists.get(playlist_id, set())

    def get_video_status(self, video_id: str) -> str:
        """Get video processing status.

        Returns "processing" for the first N calls (based on processing_delay_calls),
        then "succeeded" (or "failed" if fail_processing=True).

        Args:
            video_id: The video ID to check.

        Returns:
            Processing status string ("processing", "succeeded", or "failed").

        Raises:
            KeyError: If video_id doesn't exist.
        """
        if video_id not in self._videos:
            raise KeyError(f"Video {video_id} not found")

        video = self._videos[video_id]
        call_count = video["call_count_status"]

        # Increment call counter for next call
        video["call_count_status"] += 1

        # Return "processing" for the first N calls
        if call_count < self.processing_delay_calls:
            return "processing"

        # After delay, return final status
        if self.fail_processing:
            return "failed"
        return "succeeded"
