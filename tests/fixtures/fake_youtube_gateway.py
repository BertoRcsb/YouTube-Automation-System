"""Fake YouTube Gateway for testing — never makes real API calls."""

from typing import Any
from uuid import uuid4

from src.application.ports.youtube_gateway import (
    YouTubeChannelData,
    YouTubeGatewayPort,
    YouTubeVideoData,
)


class FakeYouTubeGateway(YouTubeGatewayPort):
    """Test double for YouTube API — fully in-memory, no real API calls."""

    def __init__(self):
        """Initialize with fake channel and videos storage."""
        self.videos: dict[str, dict[str, Any]] = {}
        self.channel = YouTubeChannelData(
            youtube_channel_id="UCtest_channel",
            name="Test Channel",
            description="Test Description",
            subscriber_count=1000,
            video_count=0,
            view_count=50000,
            uploads_playlist_id="UUtest_uploads",
        )
        # FIX 12: Processing simulation configuration
        self.processing_overrides: dict[str, dict[str, Any]] = {}  # video_id -> override config

    async def get_authenticated_channel(self) -> YouTubeChannelData:
        """Return fake authenticated channel."""
        return self.channel

    async def list_channel_videos(
        self, uploads_playlist_id: str
    ) -> tuple[list[YouTubeVideoData], int]:
        """Return fake list of videos (all videos in storage)."""
        videos = [
            YouTubeVideoData(
                youtube_video_id=vid_id,
                title=data["snippet"]["title"],
                description=data["snippet"].get("description"),
                privacy_status=data["status"]["privacyStatus"],
            )
            for vid_id, data in self.videos.items()
        ]
        return videos, 1

    async def enrich_video_metadata(self, video_ids: list[str]) -> dict[str, YouTubeVideoData]:
        """Return enriched metadata for fake videos."""
        enriched = {}
        for vid_id in video_ids:
            if vid_id in self.videos:
                data = self.videos[vid_id]
                snippet = data.get("snippet", {})
                status = data.get("status", {})
                enriched[vid_id] = YouTubeVideoData(
                    youtube_video_id=vid_id,
                    title=snippet.get("title", ""),
                    description=snippet.get("description"),
                    privacy_status=status.get("privacyStatus"),
                    category_id=snippet.get("categoryId"),
                )
        return enriched

    async def upload_video(
        self,
        file_path: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str = "20",
        privacy_status: str = "private",
    ) -> str:
        """Fake upload — returns stable test video_id, stores metadata."""
        video_id = f"test_video_{uuid4().hex[:8]}"
        self.videos[video_id] = {
            "id": video_id,
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": category_id,
            },
            "status": {
                "privacyStatus": privacy_status,
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": "succeeded",
            },
            "contentDetails": {
                "duration": "PT10M",
            },
            "statistics": {
                "viewCount": "0",
                "likeCount": "0",
                "commentCount": "0",
            },
            "thumbnails": {
                "default": {"url": f"https://fake/{video_id}/default.jpg"},
            },
        }
        return video_id

    async def get_video_details(self, video_id: str) -> dict[str, Any]:
        """Return fake video details."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")

        data = self.videos[video_id]
        snippet = data.get("snippet", {})
        status = data.get("status", {})
        return {
            "video_id": video_id,
            "title": snippet.get("title"),
            "description": snippet.get("description"),
            "tags": snippet.get("tags"),
            "category_id": snippet.get("categoryId"),
            "privacy_status": status.get("privacyStatus"),
            "thumbnails": data.get("thumbnails", {}),
        }

    async def get_video_resource(self, video_id: str) -> dict[str, Any]:
        """Return fake raw video resource."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")
        return dict(self.videos[video_id])

    async def update_video_metadata(
        self,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
    ) -> dict[str, Any]:
        """Update fake video metadata."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")

        self.videos[video_id]["snippet"]["title"] = title
        self.videos[video_id]["snippet"]["description"] = description
        self.videos[video_id]["snippet"]["tags"] = tags

        return dict(self.videos[video_id])

    async def set_thumbnail(self, video_id: str, image_path: str) -> dict[str, Any]:
        """Set fake thumbnail."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")

        self.videos[video_id]["thumbnails"]["custom"] = {
            "url": f"https://fake/{video_id}/custom.jpg",
            "width": 1280,
            "height": 720,
        }

        return {"etag": "fake_etag"}

    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        """Update fake video privacy."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")

        if privacy_status not in {"private", "unlisted", "public"}:
            raise ValueError(f"Invalid privacy status: {privacy_status}")

        self.videos[video_id]["status"]["privacyStatus"] = privacy_status

        return dict(self.videos[video_id])

    async def get_video_status(self, video_id: str) -> dict[str, Any]:
        """Return fake video status."""
        if video_id not in self.videos:
            raise ValueError(f"Video {video_id} not found")

        data = self.videos[video_id]
        status = data.get("status", {})
        processing = data.get("processingDetails", {})

        # FIX 12: Check for processing overrides (for testing timeout/failure scenarios)
        processing_status = processing.get("processingStatus")
        failure_reason = status.get("failureReason")

        if video_id in self.processing_overrides:
            override = self.processing_overrides[video_id]
            processing_status = override.get("processing_status", processing_status)
            failure_reason = override.get("failure_reason", failure_reason)

        return {
            "privacy_status": status.get("privacyStatus"),
            "upload_status": status.get("uploadStatus"),
            "processing_status": processing_status,
            "failure_reason": failure_reason,
        }

    # Test helpers

    def get_fake_videos(self) -> dict[str, dict[str, Any]]:
        """Expose internal video state for testing."""
        return self.videos.copy()

    def clear_videos(self) -> None:
        """Clear all stored videos."""
        self.videos.clear()

    def set_processing_status(
        self, video_id: str, processing_status: str, failure_reason: str | None = None
    ) -> None:
        """FIX 12: Override processing status for a video (for testing timeout/failure scenarios)."""
        self.processing_overrides[video_id] = {
            "processing_status": processing_status,
            "failure_reason": failure_reason,
        }

    def clear_processing_overrides(self) -> None:
        """FIX 12: Clear all processing status overrides."""
        self.processing_overrides.clear()
