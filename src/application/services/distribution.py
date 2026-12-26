"""Applies a changeset's optional `distribution` block (playlist, comment,
caption) to YouTube after a publish has already succeeded.

This module is intentionally called from the publish integration point (not
from the `live`/`vod` CLIs, which only ever write local changeset files) and
is designed to never raise: distribution failures must not look like the
publish itself failed.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class DistributionResult:
    playlist: dict | None = None
    comment: dict | None = None
    caption: dict | None = None
    overall_status: str = "SKIPPED"


async def apply_distribution(
    youtube_client, video_id: str, distribution: dict | None
) -> DistributionResult:
    """Apply each configured distribution action, isolating failures per-item.

    Comment-dedup note: YouTubeClient has no `list_own_comments`-equivalent
    method (only `insert_comment`), so we do not attempt to detect a
    previously-posted CTA comment here and always post when `comment_text`
    is configured. This matches the documented judgment call for this phase.
    """
    result = DistributionResult()
    if not distribution:
        return result

    attempted_error = False

    playlist_title = distribution.get("playlist_title")
    if playlist_title:
        try:
            playlists = await youtube_client.list_playlists()
            match = next(
                (p for p in playlists if str(p.get("title", "")).lower() == playlist_title.lower()),
                None,
            )
            if match is None:
                result.playlist = {
                    "status": "ERROR",
                    "reason": f"no playlist titled {playlist_title!r}",
                }
                attempted_error = True
            else:
                result.playlist = await youtube_client.add_to_playlist(
                    match["playlist_id"], video_id
                )
                if result.playlist.get("status") == "ERROR":
                    attempted_error = True
        except Exception as exc:
            logger.warning("distribution_playlist_failed", video_id=video_id, error=str(exc)[:200])
            result.playlist = {"status": "ERROR", "reason": str(exc)}
            attempted_error = True

    comment_text = distribution.get("comment_text")
    if comment_text:
        try:
            comment_id = await youtube_client.insert_comment(video_id, comment_text)
            result.comment = {"status": "ADDED", "comment_id": comment_id}
        except Exception as exc:
            logger.warning("distribution_comment_failed", video_id=video_id, error=str(exc)[:200])
            result.comment = {"status": "ERROR", "reason": str(exc)}
            attempted_error = True

    caption_srt_path = distribution.get("caption_srt_path")
    if caption_srt_path:
        caption_language = distribution.get("caption_language", "pt-BR")
        try:
            result.caption = await youtube_client.insert_caption(
                video_id, caption_srt_path, language=caption_language
            )
            if result.caption.get("status") == "ERROR":
                attempted_error = True
        except Exception as exc:
            logger.warning("distribution_caption_failed", video_id=video_id, error=str(exc)[:200])
            result.caption = {"status": "ERROR", "reason": str(exc)}
            attempted_error = True

    result.overall_status = "PARTIAL" if attempted_error else "APPLIED"
    return result
