import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

ROOT = Path("storage/working/shorts_optimization_2026-11-13")
SCHEDULE = [
    ("QZlgmm4XSOk", "2026-11-14T15:00:00Z"),
    ("NG5xR7MA8tk", "2026-11-14T18:00:00Z"),
    ("YxwPE9t8ytY", "2026-11-14T21:00:00Z"),
    ("BKhMDqX7a9g", "2026-11-14T23:30:00Z"),
    ("jN0FEPDu5Ww", "2026-11-15T01:00:00Z"),
]


async def main() -> None:
    oauth = YouTubeOAuthClient(get_secret_provider())
    client = YouTubeClient(await oauth.get_authenticated_service())
    receipts = []
    for video_id, publish_at in SCHEDULE:
        package = json.loads((ROOT / video_id / "READY_FOR_REVIEW.json").read_text())
        if package.get("status") != "READY_FOR_REVIEW":
            raise RuntimeError(f"{video_id}: package is not READY_FOR_REVIEW")
        before = await client.get_video_details(video_id)
        after = package["after"]
        await client.update_video_metadata(video_id, after["title"], after["description"], after["tags"])
        response = await asyncio.to_thread(
            client.service.videos().list(part="status", id=video_id).execute
        )
        status = response["items"][0]["status"]
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
        await asyncio.to_thread(
            client.service.videos().update(part="status", body={"id": video_id, "status": status}).execute
        )
        readback = await client.get_video_details(video_id)
        if readback.get("privacy_status") != "private" or readback.get("published_at") != publish_at:
            raise RuntimeError(f"{video_id}: schedule readback failed: {readback}")
        receipts.append({"video_id": video_id, "publish_at": publish_at, "before": before, "after": readback})
    out = ROOT / "application_result_2026-11-14.json"
    out.write_text(json.dumps({"status": "VERIFIED", "receipts": receipts}, ensure_ascii=False, indent=2) + "\n")
    print(f"VERIFIED {len(receipts)} scheduled Shorts")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_schedule_shorts_2026_11_14.py", supported="This historical script changes metadata and privacy/schedule state; reprepare through the canonical CLI.")

