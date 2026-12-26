"""Read-only reconciliation of the authenticated uploads inventory for a reviewed Short.

Conservative: any <=180s owned upload could be a Short. Unknown/missing data
is not permission to publish. No external read is executed by local tests.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from src.application.services.daily_session_store import SAO_PAULO, VIDEO_ID
from src.application.services.shorts_review_authority import ShortsReviewError


def _check(ok: bool, reason: str) -> None:
    if not ok:
        raise ShortsReviewError(reason)


def _day(value: Any) -> str:
    _check(isinstance(value, str), "unknown remote upload date")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _check(stamp.tzinfo is not None, "remote upload date lacks timezone")
    return stamp.astimezone(SAO_PAULO).date().isoformat()


async def reconcile_daily_short(
    client: Any, *, channel_id: str, source_live_id: str, allowed_retry_id: str | None = None
) -> dict[str, Any]:
    """Read every playlist page AND details for every ID; no truncated search."""
    own = await client.get_authenticated_channel()
    _check(
        own.youtube_channel_id == channel_id and bool(own.uploads_playlist_id),
        "remote inventory channel mismatch",
    )
    today = datetime.now(SAO_PAULO).date().isoformat()
    additions: dict[str, str] = {}
    token = None
    seen_tokens: set[str] = set()
    total: int | None = None
    pages = 0
    while True:
        page = await asyncio.to_thread(
            client.service.playlistItems()
            .list(
                part="snippet,contentDetails,status",
                playlistId=own.uploads_playlist_id,
                maxResults=50,
                pageToken=token,
            )
            .execute
        )
        reported = page.get("pageInfo", {}).get("totalResults")
        _check(type(reported) is int and reported >= 0, "remote inventory count unknown")
        _check(total is None or total == reported, "remote inventory changed while paging")
        total = reported
        pages += 1
        _check(isinstance(page.get("items"), list), "remote inventory page incomplete")
        for item in page["items"]:
            video_id = item["contentDetails"]["videoId"]
            _check(
                bool(VIDEO_ID.fullmatch(video_id)) and video_id not in additions,
                "remote inventory duplicate or invalid video ID",
            )
            additions[video_id] = _day(item["snippet"]["publishedAt"])
        token = page.get("nextPageToken")
        if token is None:
            break
        _check(
            isinstance(token, str) and bool(token) and token not in seen_tokens,
            "remote inventory pagination ambiguous",
        )
        seen_tokens.add(token)
    _check(total == len(additions), "remote inventory pagination incomplete")
    ids = list(additions)
    observed = set()
    today_candidates = []
    for offset in range(0, len(ids), 50):
        batch = ids[offset : offset + 50]
        result = await asyncio.to_thread(
            client.service.videos()
            .list(part="snippet,contentDetails,status", id=",".join(batch))
            .execute
        )
        _check(isinstance(result.get("items"), list), "remote video details incomplete")
        returned = set()
        for item in result["items"]:
            video_id = item["id"]
            _check(
                video_id in batch
                and video_id not in returned
                and item["snippet"]["channelId"] == channel_id,
                "remote video ownership mismatch",
            )
            returned.add(video_id)
            status = item["status"]
            _check(
                status.get("privacyStatus") in {"private", "unlisted", "public"},
                "unknown remote visibility",
            )
            days = {additions[video_id], _day(item["snippet"]["publishedAt"])}
            if status.get("publishAt") is not None:
                days.add(_day(status["publishAt"]))
            if today not in days and video_id != allowed_retry_id:
                continue
            if video_id == source_live_id:
                continue
            raw_duration = item["contentDetails"]["duration"]
            _check(
                isinstance(raw_duration, str)
                and bool(
                    re.fullmatch(r"PT(?=\d)(?:\d+H)?(?:\d+M)?(?:\d+(?:\.\d+)?S)?", raw_duration)
                ),
                "unknown remote duration",
            )
            duration = client._parse_duration(raw_duration)
            _check(
                duration > 0 and status.get("uploadStatus") == "processed",
                "daily remote upload processing or duration unknown",
            )
            if video_id == allowed_retry_id:
                _check(
                    status["privacyStatus"] == "private" and status.get("publishAt") is None,
                    "review retry is not private",
                )
            elif duration <= 180:
                today_candidates.append(video_id)
        _check(returned == set(batch), "remote video details missing IDs")
        observed.update(returned)
    _check(observed == set(ids), "remote inventory details incomplete")
    _check(allowed_retry_id is None or allowed_retry_id in observed, "remote retry ID not found")
    _check(not today_candidates, "daily Short capacity occupied by remote upload")
    _check(datetime.now(SAO_PAULO).date().isoformat() == today, "BRT date changed during inventory")
    return {
        "channel_id": channel_id,
        "day_brt": today,
        "pages": pages,
        "total": total,
        "details": len(observed),
        "inventory_ids_sha256": hashlib.sha256(json.dumps(sorted(observed)).encode()).hexdigest(),
        "allowed_retry_id": allowed_retry_id,
        "checked_at": datetime.now(UTC).isoformat(),
    }
