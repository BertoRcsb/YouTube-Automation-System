from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class YouTubeChannelData:
    """YouTube channel information."""

    youtube_channel_id: str
    name: str
    description: str | None = None
    subscriber_count: int | None = None
    video_count: int | None = None
    view_count: int | None = None
    uploads_playlist_id: str | None = None

    def __getitem__(self, key: str):
        return getattr(self, key)


@dataclass
class YouTubeVideoData:
    """YouTube video information."""

    youtube_video_id: str
    title: str
    description: str | None = None
    published_at: str | None = None
    duration_seconds: float | None = None
    privacy_status: str | None = None
    category_id: str | None = None
    default_language: str | None = None
    default_audio_language: str | None = None
    view_count: int | None = None
    like_count: int | None = None
    comment_count: int | None = None
    tags: list[str] | None = None
    thumbnails: dict | None = None
    live_broadcast_content: str | None = None
    scheduled_publish_at: str | None = None
    channel_id: str | None = None
    live_actual_start: str | None = None
    live_actual_end: str | None = None

    def __getitem__(self, key: str):
        return getattr(self, key)


@dataclass
class YouTubeSyncBatch:
    """Batch of videos fetched from a playlist page."""

    video_ids: list[str]
    page_token: str | None
    next_page_token: str | None


class YouTubeGatewayPort(ABC):
    """Port for YouTube API interactions."""

    async def list_live_broadcasts(
        self, *, broadcast_status: str = "active", max_results: int = 10
    ) -> list[dict]:
        """Optional: list the authenticated user's live broadcasts."""
        raise NotImplementedError

    async def update_live_broadcast_snippet(
        self, broadcast_id: str, *, title: str, description: str
    ) -> dict:
        """Optional: update title/description on an active liveBroadcasts resource.

        Required in addition to update_video_metadata while a broadcast is
        live — YouTube binds the displayed title/description to the
        liveBroadcasts resource during the live lifecycle, not the plain
        video snippet.
        """
        raise NotImplementedError

    async def list_playlists(self) -> list[dict]:
        """Optional: list the authenticated user's playlists."""
        raise NotImplementedError

    async def add_to_playlist(self, playlist_id: str, video_id: str) -> dict:
        """Optional: idempotently add a video to a playlist."""
        raise NotImplementedError

    async def insert_comment(self, video_id: str, text: str) -> str:
        """Optional: insert a top-level comment on a video."""
        raise NotImplementedError

    async def insert_caption(
        self, video_id: str, srt_path: str, *, language: str = "pt-BR", name: str = ""
    ) -> dict:
        """Optional: upload an SRT caption track for a video."""
        raise NotImplementedError

    async def schedule_video(self, video_id: str, publish_at: str) -> dict:
        """Schedule a never-published private video while preserving status fields."""
        raise NotImplementedError

    @abstractmethod
    async def get_authenticated_channel(self) -> YouTubeChannelData:
        """Get authenticated channel information."""

    @abstractmethod
    async def list_channel_videos(
        self, uploads_playlist_id: str
    ) -> tuple[list[YouTubeVideoData], int]:
        """
        List all videos from channel uploads playlist.

        Uses playlistItems.list to fetch videos from the uploads playlist,
        handling pagination automatically.
        """

    @abstractmethod
    async def enrich_video_metadata(self, video_ids: list[str]) -> dict[str, YouTubeVideoData]:
        """
        Enrich video metadata by fetching detailed information.

        Uses videos.list with batches of up to 50 IDs to fetch:
        - contentDetails (duration)
        - statistics (views, likes, comments)
        - status (privacy_status)
        """

    @abstractmethod
    async def upload_video(
        self,
        file_path: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str = "20",
        privacy_status: str = "private",
    ) -> str:
        """
        Upload a video to YouTube.

        Args:
            file_path: Path to video file to upload
            title: Video title
            description: Video description
            tags: List of tags/keywords
            category_id: YouTube category ID (default: 20 = Gaming)
            privacy_status: Privacy status ('private', 'unlisted', 'public')

        Returns:
            YouTube video ID of the uploaded video
        """

    @abstractmethod
    async def get_video_status(self, video_id: str) -> dict:
        """
        Get video status information.

        Returns:
            Dict with privacy_status, upload_status, processing_status, failure_reason
        """

    @abstractmethod
    async def update_video_metadata(
        self, video_id: str, title: str, description: str, tags: list[str]
    ) -> dict:
        """
        Update video metadata after upload.

        Args:
            video_id: YouTube video ID
            title: New video title
            description: New video description
            tags: New list of tags

        Returns:
            Dict with updated video metadata

        Raises:
            Exception: If metadata update fails
        """

    @abstractmethod
    async def set_thumbnail(self, video_id: str, image_path: str) -> dict:
        """
        Set custom thumbnail for uploaded video.

        Args:
            video_id: YouTube video ID
            image_path: Path to thumbnail image file

        Returns:
            Dict with thumbnail upload result

        Raises:
            Exception: If thumbnail upload fails
        """

    @abstractmethod
    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict:
        """
        Update video privacy status.

        Args:
            video_id: YouTube video ID
            privacy_status: New privacy status ('private', 'unlisted', 'public')

        Returns:
            Dict with updated video status
        """
