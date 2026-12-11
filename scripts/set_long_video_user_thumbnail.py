#!/usr/bin/env python3
"""Set the user-provided thumbnail on the one long Arma Reforger video."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider


VIDEO_ID = "sswNFnmWuRM"
EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"
IMAGE = Path(
    "storage/working/arma_reforger_seo_2026-11-08/thumbnails/sswNFnmWuRM_user.jpg"
)
RESULT = Path(
    "storage/working/arma_reforger_seo_2026-11-08/user_thumbnail_result.json"
)


async def fetch(client: YouTubeClient) -> dict:
    response = await asyncio.to_thread(
        client.service.videos()
        .list(part="snippet,status,contentDetails", id=VIDEO_ID)
        .execute
    )
    items = response.get("items", [])
    if not items:
        raise RuntimeError(f"video not found: {VIDEO_ID}")
    return items[0]


async def main() -> None:
    if not IMAGE.is_file():
        raise FileNotFoundError(IMAGE)
    if IMAGE.stat().st_size > 2 * 1024 * 1024:
        raise RuntimeError(f"thumbnail exceeds 2 MiB: {IMAGE}")

    credentials = await YouTubeOAuthClient(
        get_secret_provider()
    ).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            f"authenticated channel mismatch: {channel.youtube_channel_id}"
        )
    before = await fetch(client)
    before_status = dict(before.get("status", {}))
    before_thumb = before.get("snippet", {}).get("thumbnails", {})
    await client.set_thumbnail(VIDEO_ID, str(IMAGE.resolve()))
    after = await fetch(client)
    after_status = dict(after.get("status", {}))
    after_thumb = after.get("snippet", {}).get("thumbnails", {})
    if not after_thumb:
        raise RuntimeError("thumbnail readback returned no thumbnails")
    for key in ("privacyStatus", "publishAt"):
        if after_status.get(key) != before_status.get(key):
            raise RuntimeError(
                f"status changed unexpectedly: {key} "
                f"before={before_status.get(key)!r} after={after_status.get(key)!r}"
            )
    result = {
        "status": "COMPLETE",
        "video_id": VIDEO_ID,
        "thumbnail_file": str(IMAGE.resolve()),
        "thumbnail_bytes": IMAGE.stat().st_size,
        "applied_at": datetime.now(UTC).isoformat(),
        "before_thumbnail_kinds": sorted(before_thumb),
        "after_thumbnail_kinds": sorted(after_thumb),
        "privacyStatus": after_status.get("privacyStatus"),
        "publishAt": after_status.get("publishAt"),
        "title": after.get("snippet", {}).get("title"),
    }
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("set_long_video_user_thumbnail.py", supported="Historical thumbnail updates must be reissued as a reviewed package and applied through the Gateway.")

