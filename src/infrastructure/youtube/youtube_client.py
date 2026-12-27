import asyncio
import json
import re
from datetime import UTC, datetime
from typing import Any

import structlog
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from src.application.ports.youtube_gateway import (
    YouTubeChannelData,
    YouTubeGatewayPort,
    YouTubeVideoData,
)
from src.application.services.retry_policy import RetryCategory, RetryPolicy

logger = structlog.get_logger(__name__)


class YouTubeApiError(Exception):
    """Raised when YouTube API call fails."""

    pass


class QuotaExceededError(YouTubeApiError):
    """Raised when YouTube API quota is exceeded (HTTP 403 with quotaExceeded reason)."""

    pass


class TransientYouTubeError(YouTubeApiError):
    """Raised when YouTube API encounters a transient error (429, 5xx) that can be retried."""

    pass


def _required_comment_thread_id(response: object) -> str:
    """Reject malformed successful responses rather than pretending a comment was created."""
    value = response.get("id") if isinstance(response, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise YouTubeApiError("Failed to insert comment: response lacks a valid thread id")
    return value


class YouTubeClient(YouTubeGatewayPort):
    """YouTube Data API v3 client."""

    def __init__(self, credentials):
        self.credentials = credentials
        self.service = build("youtube", "v3", credentials=credentials)
        self.retry_policy = RetryPolicy(max_attempts=3)

    @staticmethod
    def _classify_http_error(error: HttpError) -> tuple[YouTubeApiError, RetryCategory]:
        """
        Classify an HttpError and return the appropriate exception type and retry category.

        Returns:
            Tuple of (exception_instance, retry_category)
        """
        status = error.resp.status
        # Google HttpError provides its actual JSON body in content. Older
        # wrappers may expose get_json(); retain that fallback for compatibility.
        try:
            error_content = json.loads(error.content)
        except (ValueError, TypeError):
            error_content = error.resp.get_json() if hasattr(error.resp, "get_json") else {}
        reason = ""
        if isinstance(error_content, dict):
            detail = error_content.get("error")
            if isinstance(detail, dict):
                reasons = detail.get("errors")
                if isinstance(reasons, list):
                    for entry in reasons:
                        if isinstance(entry, dict) and isinstance(entry.get("reason"), str):
                            reason = entry["reason"]
                            if "quotaExceeded" in reason:
                                break

        exc: YouTubeApiError
        # 403 with quotaExceeded
        if status == 403 and "quotaExceeded" in reason:
            exc = QuotaExceededError(f"YouTube API quota exceeded: {reason}")
            return exc, RetryCategory.RATE_LIMIT

        # 429 Too Many Requests
        if status == 429:
            exc = TransientYouTubeError(f"YouTube API rate limited: {error}")
            return exc, RetryCategory.RATE_LIMIT

        # 5xx server errors
        if 500 <= status < 600:
            exc = TransientYouTubeError(f"YouTube API server error (HTTP {status}): {error}")
            return exc, RetryCategory.TRANSIENT

        # Other errors
        exc = YouTubeApiError(f"YouTube API error (HTTP {status}): {error}")
        return exc, RetryCategory.PROVIDER_ERROR

    async def get_authenticated_channel(self) -> YouTubeChannelData:
        """Get authenticated channel information with statistics."""
        try:
            request = self.service.channels().list(
                part="snippet,contentDetails,statistics",
                mine=True,
            )
            response = await asyncio.to_thread(request.execute)

            if not response.get("items"):
                raise YouTubeApiError("No authenticated channel found")

            channel = response["items"][0]
            stats = channel.get("statistics", {})
            uploads_playlist_id = (
                channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
            )

            return YouTubeChannelData(
                youtube_channel_id=channel["id"],
                name=channel["snippet"]["title"],
                description=channel["snippet"].get("description"),
                subscriber_count=int(stats.get("subscriberCount", 0))
                if stats.get("subscriberCount")
                else None,
                video_count=int(stats.get("videoCount", 0)) if stats.get("videoCount") else None,
                view_count=int(stats.get("viewCount", 0)) if stats.get("viewCount") else None,
                uploads_playlist_id=uploads_playlist_id,
            )
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get channel: {e}") from e

    async def get_channel_branding(self) -> dict[str, Any]:
        """Read the authenticated channel's complete brandingSettings (read-only)."""
        from src.domain.value_objects.channel_keywords import parse_keywords

        try:
            request = self.service.channels().list(part="brandingSettings,snippet", mine=True)
            response = await asyncio.to_thread(request.execute)
            if not response.get("items"):
                raise YouTubeApiError("No authenticated channel found")
            item = response["items"][0]
            branding = item.get("brandingSettings") or {}
            channel = branding.get("channel") or {}
            return {
                "channel_id": item["id"],
                "branding_settings": branding,
                "keywords": parse_keywords(channel.get("keywords")),
                "description": channel.get("description") or "",
                "default_language": channel.get("defaultLanguage"),
            }
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get channel branding: {e}") from e

    async def update_channel_branding(
        self, channel_id: str, branding_settings: dict[str, Any]
    ) -> dict[str, Any]:
        """Send the complete brandingSettings part (channels.update replaces the part)."""
        try:
            request = self.service.channels().update(
                part="brandingSettings",
                body={"id": channel_id, "brandingSettings": branding_settings},
            )
            return dict(await asyncio.to_thread(request.execute))
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to update channel branding: {e}") from e

    async def list_channel_videos(
        self, uploads_playlist_id: str
    ) -> tuple[list[YouTubeVideoData], int]:
        """
        List all videos from uploads playlist using playlistItems.

        This fetches videos from the uploads playlist, handling pagination automatically
        to retrieve all videos in the channel.
        """
        try:
            videos: list[YouTubeVideoData] = []
            next_page_token = None
            pages_fetched = 0

            while True:
                request = self.service.playlistItems().list(
                    part="snippet,contentDetails,status",
                    playlistId=uploads_playlist_id,
                    maxResults=50,
                    pageToken=next_page_token,
                )
                response = await asyncio.to_thread(request.execute)
                pages_fetched += 1

                for item in response.get("items", []):
                    video_id = item.get("contentDetails", {}).get("videoId") or item.get(
                        "snippet", {}
                    ).get("resourceId", {}).get("videoId")
                    if video_id:
                        videos.append(
                            YouTubeVideoData(
                                youtube_video_id=video_id,
                                title=item.get("snippet", {}).get("title") or "",
                                description=item.get("snippet", {}).get("description"),
                                published_at=item.get("snippet", {}).get("publishedAt"),
                            )
                        )

                next_page_token = response.get("nextPageToken")
                if not next_page_token:
                    break

            logger.info("playlist_fetch_complete", videos_found=len(videos), pages=pages_fetched)
            return videos, pages_fetched
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to list videos from playlist: {e}") from e

    @classmethod
    def map_video_metadata(cls, item: dict[str, Any]) -> YouTubeVideoData:
        """Map an official videos.list item without any network operation."""
        video_id = item["id"]
        snippet = item.get("snippet", {})
        content = item.get("contentDetails", {})
        stats = item.get("statistics", {})
        status = item.get("status", {})
        live = item.get("liveStreamingDetails")
        live = live if isinstance(live, dict) else {}

        duration = cls._parse_duration(content.get("duration", ""))

        return YouTubeVideoData(
            youtube_video_id=video_id,
            title=snippet.get("title") or "",
            description=snippet.get("description"),
            published_at=snippet.get("publishedAt"),
            duration_seconds=duration,
            privacy_status=status.get("privacyStatus"),
            scheduled_publish_at=status.get("publishAt"),
            category_id=snippet.get("categoryId"),
            default_language=snippet.get("defaultLanguage"),
            default_audio_language=snippet.get("defaultAudioLanguage"),
            view_count=int(stats.get("viewCount", 0)) if stats.get("viewCount") else None,
            like_count=int(stats.get("likeCount", 0)) if stats.get("likeCount") else None,
            comment_count=int(stats.get("commentCount", 0)) if stats.get("commentCount") else None,
            tags=snippet.get("tags"),
            thumbnails=snippet.get("thumbnails"),
            live_broadcast_content=snippet.get("liveBroadcastContent"),
            channel_id=snippet.get("channelId"),
            live_actual_start=live.get("actualStartTime"),
            live_actual_end=live.get("actualEndTime"),
        )

    async def enrich_video_metadata(self, video_ids: list[str]) -> dict[str, YouTubeVideoData]:
        """
        Enrich video metadata using videos.list with batches.

        Fetches up to 50 videos per API request to get:
        - contentDetails (duration)
        - statistics (views, likes, comments)
        - status (privacy_status)
        - liveStreamingDetails (actual broadcast start/end)
        """
        try:
            enriched: dict[str, YouTubeVideoData] = {}
            batch_size = 50

            # Process in batches of 50 (API limit)
            for i in range(0, len(video_ids), batch_size):
                batch = video_ids[i : i + batch_size]
                request = self.service.videos().list(
                    part="snippet,contentDetails,statistics,status,liveStreamingDetails",
                    id=",".join(batch),
                )
                response = await asyncio.to_thread(request.execute)

                for item in response.get("items", []):
                    mapped = self.map_video_metadata(item)
                    enriched[mapped.youtube_video_id] = mapped

            logger.info("metadata_enrichment_complete", videos_enriched=len(enriched))
            return enriched
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to enrich video metadata: {e}") from e

    async def get_video_details(self, video_id: str) -> dict[str, Any]:
        """Fetch a single video's full metadata."""
        try:
            request = self.service.videos().list(
                part="snippet,contentDetails,statistics,status",
                id=video_id,
            )
            response = await asyncio.to_thread(request.execute)
            items = response.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")

            item = items[0]
            snippet = item.get("snippet", {})
            content = item.get("contentDetails", {})
            stats = item.get("statistics", {})
            status = item.get("status", {})
            thumbnails = snippet.get("thumbnails", {})
            return {
                "video_id": item.get("id", video_id),
                "channel_id": snippet.get("channelId"),
                "channel_title": snippet.get("channelTitle"),
                "title": snippet.get("title"),
                "description": snippet.get("description"),
                "tags": snippet.get("tags"),
                "category_id": snippet.get("categoryId"),
                "published_at": snippet.get("publishedAt"),
                "scheduled_publish_at_utc": status.get("publishAt"),
                "default_language": snippet.get("defaultLanguage"),
                "default_audio_language": snippet.get("defaultAudioLanguage"),
                "privacy_status": status.get("privacyStatus"),
                "duration_seconds": self._parse_duration(content.get("duration", "")),
                "view_count": int(stats.get("viewCount", 0)) if stats.get("viewCount") else None,
                "like_count": int(stats.get("likeCount", 0)) if stats.get("likeCount") else None,
                "comment_count": int(stats.get("commentCount", 0))
                if stats.get("commentCount")
                else None,
                "thumbnails": thumbnails,
            }
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get video details: {e}") from e

    async def get_video_resource(self, video_id: str) -> dict[str, Any]:
        """Fetch the raw video resource needed for update guards."""
        try:
            request = self.service.videos().list(
                part="snippet,status",
                id=video_id,
            )
            response = await asyncio.to_thread(request.execute)
            items = response.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")
            return dict(items[0])
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get video resource: {e}") from e

    async def update_video_metadata(
        self,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str | None = None,
        default_language: str | None = None,
        default_audio_language: str | None = None,
    ) -> dict[str, Any]:
        """Update only snippet metadata approved by a changeset."""
        try:
            current = await self.get_video_resource(video_id)
            current_snippet = current.get("snippet", {})
            # videos.update replaces the supplied snippet. Keep only writable
            # snippet fields. Read-only fields such as channelId, publishedAt,
            # and thumbnails can cause YouTube to accept tags while silently
            # ignoring title and description.
            snippet = {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": category_id or current_snippet.get("categoryId") or "20",
            }
            preserved_language = default_language or current_snippet.get("defaultLanguage")
            preserved_audio_language = default_audio_language or current_snippet.get(
                "defaultAudioLanguage"
            )
            if preserved_language:
                snippet["defaultLanguage"] = preserved_language
            if preserved_audio_language:
                snippet["defaultAudioLanguage"] = preserved_audio_language

            request = self.service.videos().update(
                part="snippet",
                body={
                    "id": video_id,
                    "snippet": snippet,
                },
            )
            response = await asyncio.to_thread(request.execute)
            return dict(response)
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to update video metadata: {e}") from e

    async def list_videos(self, channel_id: str, max_results: int = 50) -> list[dict[str, Any]]:
        """Backward-compatible wrapper used by legacy tests."""
        try:
            videos: list[dict[str, Any]] = []
            page_token: str | None = None

            while len(videos) < max_results:
                request = self.service.search().list(
                    part="snippet",
                    channelId=channel_id,
                    order="date",
                    maxResults=min(50, max_results - len(videos)),
                    type="video",
                    pageToken=page_token,
                )
                response = await asyncio.to_thread(request.execute)

                for item in response.get("items", []):
                    if len(videos) >= max_results:
                        break
                    video_id = item.get("id", {}).get("videoId")
                    snippet = item.get("snippet", {})
                    if not video_id:
                        continue
                    videos.append(
                        {
                            "youtube_video_id": video_id,
                            "title": snippet.get("title") or "",
                            "description": snippet.get("description"),
                            "published_at": snippet.get("publishedAt"),
                        }
                    )

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            return videos
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to list videos: {e}") from e

    async def upload_video(
        self,
        file_path: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str = "20",
        privacy_status: str = "private",
        default_language: str | None = None,
        default_audio_language: str | None = None,
    ) -> str:
        """Upload a local video file via resumable upload. Returns the new video_id."""
        try:
            snippet: dict[str, str | list[str]] = {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": category_id,
            }
            if default_language:
                snippet["defaultLanguage"] = default_language
            if default_audio_language:
                snippet["defaultAudioLanguage"] = default_audio_language
            body = {
                "snippet": snippet,
                "status": {
                    "privacyStatus": privacy_status,
                    "selfDeclaredMadeForKids": False,
                },
            }
            media = MediaFileUpload(file_path, chunksize=8 * 1024 * 1024, resumable=True)
            request = self.service.videos().insert(
                part="snippet,status", body=body, media_body=media
            )

            response = None
            while response is None:
                status, response = request.next_chunk(num_retries=5)
                if status:
                    logger.info(
                        "youtube_upload_progress",
                        file=file_path,
                        progress_percent=round(status.progress() * 100, 1),
                    )

            video_id = str(response["id"])
            logger.info("youtube_upload_complete", video_id=video_id, file=file_path)
            return video_id
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to upload video: {e}") from e

    async def set_thumbnail(self, video_id: str, image_path: str) -> dict[str, Any]:
        """Upload and set a custom thumbnail for a video."""
        try:
            media = MediaFileUpload(image_path)
            request = self.service.thumbnails().set(videoId=video_id, media_body=media)
            response = await asyncio.to_thread(request.execute)
            return dict(response)
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to set thumbnail: {e}") from e

    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        """Update only the privacy status of a video, preserving other status fields."""
        if privacy_status not in {"private", "unlisted", "public"}:
            raise YouTubeApiError(f"Invalid privacy status: {privacy_status}")
        try:
            current = await asyncio.to_thread(
                self.service.videos().list(part="status", id=video_id).execute
            )
            items = current.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")
            status = items[0].get("status", {})
            status["privacyStatus"] = privacy_status
            request = self.service.videos().update(
                part="status",
                body={"id": video_id, "status": status},
            )
            response = await asyncio.to_thread(request.execute)
            logger.info("youtube_privacy_updated", video_id=video_id, privacy=privacy_status)
            return dict(response)
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to update privacy: {e}") from e

    async def schedule_video(self, video_id: str, publish_at: str) -> dict[str, Any]:
        """Schedule a private, never-published upload without dropping status fields."""
        try:
            scheduled = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise YouTubeApiError(f"Invalid publish_at: {publish_at}") from exc
        if scheduled.tzinfo is None:
            raise YouTubeApiError("publish_at must include a timezone")
        if scheduled.astimezone(UTC) <= datetime.now(UTC):
            raise YouTubeApiError("publish_at must be in the future")
        try:
            current = await asyncio.to_thread(
                self.service.videos().list(part="status,snippet", id=video_id).execute
            )
            items = current.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")
            item = items[0]
            status = dict(item.get("status", {}))
            if status.get("privacyStatus") != "private":
                raise YouTubeApiError("Only private videos can be scheduled")
            # snippet.publishedAt is always set to the upload time, even for
            # private videos -- it is not a "made public" signal. The real
            # already-scheduled/published indicator is status.publishAt.
            if status.get("publishAt"):
                raise YouTubeApiError("Video has already been scheduled")
            status["privacyStatus"] = "private"
            status["publishAt"] = scheduled.astimezone(UTC).isoformat().replace("+00:00", "Z")
            response = await asyncio.to_thread(
                self.service.videos()
                .update(part="status", body={"id": video_id, "status": status})
                .execute
            )
            return dict(response)
        except HttpError as e:
            classified, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error",
                error_type=type(classified).__name__,
                category=category,
                exc_info=e,
            )
            raise classified from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to schedule video: {e}") from e

    async def get_video_status(self, video_id: str) -> dict[str, Any]:
        """Fetch privacy/upload/processing status for verification steps."""
        try:
            request = self.service.videos().list(part="status,processingDetails", id=video_id)
            response = await asyncio.to_thread(request.execute)
            items = response.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")
            status = items[0].get("status", {})
            processing = items[0].get("processingDetails", {})
            return {
                "privacy_status": status.get("privacyStatus"),
                "scheduled_publish_at_utc": status.get("publishAt"),
                "upload_status": status.get("uploadStatus"),
                "processing_status": processing.get("processingStatus"),
                "failure_reason": status.get("failureReason"),
            }
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get video status: {e}") from e

    async def get_video_duration(self, video_id: str) -> float:
        """Backward-compatible wrapper used by legacy tests."""
        try:
            request = self.service.videos().list(
                part="contentDetails",
                id=video_id,
            )
            response = await asyncio.to_thread(request.execute)
            items = response.get("items", [])
            if not items:
                raise YouTubeApiError("Video not found")
            content = items[0].get("contentDetails", {})
            return self._parse_duration(content.get("duration", ""))
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to get video duration: {e}") from e

    async def list_live_broadcasts(
        self,
        *,
        broadcast_status: str = "active",
        max_results: int = 10,
        broadcast_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List the authenticated user's live broadcasts matching a status."""
        try:
            target_filter = (
                {"id": broadcast_id} if broadcast_id else {"broadcastStatus": broadcast_status}
            )
            request = self.service.liveBroadcasts().list(
                part="id,snippet,status,contentDetails",
                maxResults=max_results,
                **target_filter,
            )
            response = await asyncio.to_thread(request.execute)
            broadcasts = []
            for item in response.get("items", []):
                snippet = item.get("snippet", {})
                status = item.get("status", {})
                broadcasts.append(
                    {
                        "broadcast_id": item["id"],
                        "title": snippet.get("title"),
                        "description": snippet.get("description", ""),
                        "life_cycle_status": status.get("lifeCycleStatus"),
                        "privacy_status": status.get("privacyStatus"),
                        "scheduled_start": snippet.get("scheduledStartTime"),
                        "actual_start": snippet.get("actualStartTime"),
                        **(
                            {"channel_id": snippet["channelId"]} if snippet.get("channelId") else {}
                        ),
                        **(
                            {"actual_end": snippet["actualEndTime"]}
                            if snippet.get("actualEndTime")
                            else {}
                        ),
                    }
                )
            return broadcasts
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to list live broadcasts: {e}") from e

    async def update_live_broadcast_snippet(
        self,
        broadcast_id: str,
        *,
        title: str,
        description: str,
    ) -> dict[str, Any]:
        """Update title/description on the liveBroadcasts resource.

        While a broadcast is live, YouTube binds the displayed title and
        description to the liveBroadcasts resource, not the plain video
        snippet. Writing only via videos.update silently has no visible
        effect on an active broadcast's title/description (tags, category
        and other video-only fields are unaffected and still work through
        videos.update). This call is required in addition to that one.
        """
        try:
            request = self.service.liveBroadcasts().list(part="snippet", id=broadcast_id)
            response = await asyncio.to_thread(request.execute)
            items = response.get("items", [])
            if not items:
                raise YouTubeApiError(f"Live broadcast not found: {broadcast_id}")
            snippet = dict(items[0].get("snippet", {}))
            snippet["title"] = title
            snippet["description"] = description
            request = self.service.liveBroadcasts().update(
                part="snippet",
                body={"id": broadcast_id, "snippet": snippet},
            )
            response = await asyncio.to_thread(request.execute)
            return dict(response)
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to update live broadcast snippet: {e}") from e

    async def list_playlists(self) -> list[dict[str, Any]]:
        """List all playlists owned by the authenticated user, paginated."""
        try:
            playlists: list[dict[str, Any]] = []
            next_page_token = None

            while True:
                request = self.service.playlists().list(
                    part="snippet",
                    mine=True,
                    maxResults=50,
                    pageToken=next_page_token,
                )
                response = await asyncio.to_thread(request.execute)
                for item in response.get("items", []):
                    playlists.append(
                        {
                            "playlist_id": item["id"],
                            "title": item.get("snippet", {}).get("title"),
                        }
                    )
                next_page_token = response.get("nextPageToken")
                if not next_page_token:
                    break

            return playlists
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to list playlists: {e}") from e

    async def add_to_playlist(self, playlist_id: str, video_id: str) -> dict[str, Any]:
        """Add a video to a playlist, idempotently.

        Implementation note: the Data API's playlistItems.list does not expose a
        reliable `videoId` query filter across all client library versions, so we
        paginate the playlist's items (same pattern as list_playlists) and check
        client-side whether any item's contentDetails.videoId already matches.
        """
        try:
            next_page_token = None
            while True:
                request = self.service.playlistItems().list(
                    part="contentDetails",
                    playlistId=playlist_id,
                    maxResults=50,
                    pageToken=next_page_token,
                )
                response = await asyncio.to_thread(request.execute)
                for item in response.get("items", []):
                    existing_video_id = item.get("contentDetails", {}).get("videoId")
                    if existing_video_id == video_id:
                        return {
                            "status": "ALREADY_PRESENT",
                            "playlist_id": playlist_id,
                            "video_id": video_id,
                        }
                next_page_token = response.get("nextPageToken")
                if not next_page_token:
                    break

            insert_request = self.service.playlistItems().insert(
                part="snippet",
                body={
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": video_id},
                    }
                },
            )
            result = await asyncio.to_thread(insert_request.execute)
            return {
                "status": "ADDED",
                "playlist_id": playlist_id,
                "video_id": video_id,
                "item_id": result["id"],
            }
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to add video to playlist: {e}") from e

    async def video_in_playlist(self, playlist_id: str, video_id: str) -> bool:
        """Read back playlist membership using the real playlistItems API."""
        next_page_token = None
        while True:
            response = await asyncio.to_thread(
                self.service.playlistItems()
                .list(
                    part="contentDetails",
                    playlistId=playlist_id,
                    maxResults=50,
                    pageToken=next_page_token,
                )
                .execute
            )
            if any(
                item.get("contentDetails", {}).get("videoId") == video_id
                for item in response.get("items", [])
            ):
                return True
            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                return False

    async def insert_comment(self, video_id: str, text: str) -> str:
        """Insert a top-level comment on a video; returns the comment thread id."""
        try:
            request = self.service.commentThreads().insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "topLevelComment": {"snippet": {"textOriginal": text}},
                    }
                },
            )
            result = await asyncio.to_thread(request.execute)
            return _required_comment_thread_id(result)
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to insert comment: {e}") from e

    async def insert_caption(
        self, video_id: str, srt_path: str, *, language: str = "pt-BR", name: str = ""
    ) -> dict[str, Any]:
        """Upload an SRT caption track for a video, skipping if one already matches."""
        try:
            list_request = self.service.captions().list(part="snippet", videoId=video_id)
            list_response = await asyncio.to_thread(list_request.execute)
            for item in list_response.get("items", []):
                snippet = item.get("snippet", {})
                if snippet.get("language") == language and snippet.get("name") == name:
                    return {"status": "ALREADY_EXISTS", "caption_id": item["id"]}

            media = MediaFileUpload(srt_path, mimetype="application/octet-stream")
            insert_request = self.service.captions().insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "language": language,
                        "name": name,
                        "isDraft": False,
                    }
                },
                media_body=media,
            )
            result = await asyncio.to_thread(insert_request.execute)
            return {"status": "INSERTED", "caption_id": result["id"]}
        except HttpError as e:
            exc, category = self._classify_http_error(e)
            logger.error(
                "youtube_http_error", error_type=type(exc).__name__, category=category, exc_info=e
            )
            raise exc from e
        except YouTubeApiError:
            raise
        except Exception as e:
            logger.error("youtube_api_error", error=str(e), exc_info=e)
            raise YouTubeApiError(f"Failed to insert caption: {e}") from e

    @staticmethod
    def _parse_duration(duration_str: str) -> float:
        """Parse ISO 8601 duration string to seconds."""
        if not duration_str:
            return 0.0

        match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", duration_str)
        if not match:
            return 0.0

        hours, minutes, seconds = match.groups()
        return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)
