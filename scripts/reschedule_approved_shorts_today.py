#!/usr/bin/env python3
"""Move the three approved private Shorts to the owner's requested slots."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

WORK = ROOT / "storage/working/reschedule_approved_shorts_2026-11-11"
STATE = WORK / "state.json"
TARGETS = [
    # UTC equivalents for 11/11, 18:00, 20:00, 22:00 BRT (UTC-3).
    ("7rO-6_FAAiY", "-dQeS8XwGVU", "2026-11-11T21:00:00Z"),
    ("0Q6hVW7MttE", "LmvlDRFhbUw", "2026-11-11T23:00:00Z"),
    ("k00wdYaumos", "2sp-NT9ZBeM", "2026-11-12T01:00:00Z"),
]


def save(data: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


async def main() -> int:
    data = {"started_at": datetime.now(UTC).isoformat(), "targets": []}
    save(data)
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    thumb_dir = ROOT / "storage/working/relaunch_approved_shorts_2026-11-11"

    for video_id, original_id, publish_at in TARGETS:
        thumbnail = thumb_dir / f"{original_id}.jpg"
        if not thumbnail.is_file():
            raise RuntimeError(f"Missing preserved thumbnail: {thumbnail}")
        details = await client.get_video_details(video_id)
        if details.get("privacy_status") != "private":
            raise RuntimeError(f"{video_id} is not private and cannot be rescheduled")

        # Reapply the exact saved thumbnail before the scheduled release.
        await client.set_thumbnail(video_id, str(thumbnail))
        raw = await client.get_video_resource(video_id)
        status = dict(raw.get("status", {}))
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
        await asyncio.to_thread(
            client.service.videos().update(
                part="status", body={"id": video_id, "status": status}
            ).execute
        )
        actual = None
        for _ in range(6):
            current = await client.get_video_resource(video_id)
            actual = current.get("status", {}).get("publishAt")
            if actual == publish_at:
                break
            await asyncio.sleep(2)
        if actual != publish_at:
            raise RuntimeError(f"Schedule readback failed for {video_id}: {actual}")
        data["targets"].append({
            "video_id": video_id,
            "original_id": original_id,
            "thumbnail_reapplied": True,
            "publish_at_utc": publish_at,
            "scheduled_verified": True,
        })
        save(data)

    data["status"] = "RESCHEDULE_COMPLETE"
    data["completed_at"] = datetime.now(UTC).isoformat()
    save(data)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("reschedule_approved_shorts_today.py", supported="Schedule changes must use a registered OrderLedger order and Gateway schedule operation.")

