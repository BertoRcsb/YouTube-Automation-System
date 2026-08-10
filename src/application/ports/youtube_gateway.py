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

    @abstractmethod
    async def get_authenticated_channel(self) -> YouTubeChannelData:
        """Get authenticated channel information."""

    @abstractmethod
    async def list_channel_videos(self, uploads_playlist_id: str) -> tuple[list[YouTubeVideoData], int]:
        """
        List all videos from channel uploads playlist.

        Uses playlistItems.list to fetch videos from the uploads playlist,
        handling pagination automatically.
        """

    @abstractmethod
    async def enrich_video_metadata(
        self, video_ids: list[str]
    ) -> dict[str, YouTubeVideoData]:
        """
        Enrich video metadata by fetching detailed information.

        Uses videos.list with batches of up to 50 IDs to fetch:
        - contentDetails (duration)
        - statistics (views, likes, comments)
        - status (privacy_status)
        """
