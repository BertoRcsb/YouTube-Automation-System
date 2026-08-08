from typing import Any

import structlog
from googleapiclient.discovery import build

logger = structlog.get_logger(__name__)


class YouTubeApiError(Exception):
    """Raised when YouTube API call fails."""

    pass


class YouTubeClient:
    """YouTube Data API v3 client."""

    def __init__(self, credentials):
        self.credentials = credentials
        self.service = build("youtube", "v3", credentials=credentials)

    async def get_authenticated_channel(self) -> dict:
        """Get authenticated channel information."""
        try:
            request = self.service.channels().list(
                part="snippet,statistics",
                mine=True,
            )
            response = request.execute()

            if not response.get("items"):
                raise YouTubeApiError("No authenticated channel found")

            channel = response["items"][0]
            return {
                "youtube_channel_id": channel["id"],
                "name": channel["snippet"]["title"],
                "description": channel["snippet"].get("description"),
            }
        except Exception as e:
            logger.error("youtube_api_error", error=str(e))
            raise YouTubeApiError(f"Failed to get channel: {e}") from e

    async def list_videos(self, channel_id: str, max_results: int = 50) -> list[dict]:
        """List videos for a channel."""
        try:
            videos: list[dict[str, Any]] = []
            next_page_token = None

            while len(videos) < max_results:
                request = self.service.search().list(
                    part="snippet",
                    channelId=channel_id,
                    type="video",
                    maxResults=min(50, max_results - len(videos)),
                    pageToken=next_page_token,
                    order="date",
                )
                response = request.execute()

                for item in response.get("items", []):
                    if item["id"]["kind"] == "youtube#video":
                        videos.append(
                            {
                                "youtube_video_id": item["id"]["videoId"],
                                "title": item["snippet"]["title"],
                                "description": item["snippet"]["description"],
                                "published_at": item["snippet"]["publishedAt"],
                            }
                        )

                next_page_token = response.get("nextPageToken")
                if not next_page_token:
                    break

            return videos
        except Exception as e:
            logger.error("youtube_api_error", error=str(e))
            raise YouTubeApiError(f"Failed to list videos: {e}") from e

    async def get_video_duration(self, video_id: str) -> float:
        """Get video duration in seconds."""
        try:
            request = self.service.videos().list(
                part="contentDetails",
                id=video_id,
            )
            response = request.execute()

            if not response.get("items"):
                raise YouTubeApiError(f"Video not found: {video_id}")

            duration_str = response["items"][0]["contentDetails"]["duration"]
            return self._parse_duration(duration_str)
        except Exception as e:
            logger.error("youtube_api_error", error=str(e))
            raise YouTubeApiError(f"Failed to get video duration: {e}") from e

    @staticmethod
    def _parse_duration(duration_str: str) -> float:
        """Parse ISO 8601 duration string to seconds."""
        import re
        match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", duration_str)
        if not match:
            return 0.0

        hours, minutes, seconds = match.groups()
        return (
            int(hours or 0) * 3600
            + int(minutes or 0) * 60
            + float(seconds or 0)
        )
