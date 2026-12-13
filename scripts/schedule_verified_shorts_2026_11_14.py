import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import _has_write_scope, get_secret_provider

EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"
RESULT = Path("storage/working/shorts_optimization_2026-11-13/schedule_result.json")

SCHEDULE = {
    "QZlgmm4XSOk": "2026-11-14T15:00:00Z",
    "NG5xR7MA8tk": "2026-11-14T18:00:00Z",
    "YxwPE9t8ytY": "2026-11-14T21:00:00Z",
    "BKhMDqX7a9g": "2026-11-14T23:30:00Z",
    "jN0FEPDu5Ww": "2026-11-15T01:00:00Z",
}

async def main() -> None:
    print("schedule: starting authenticated read/write flow", flush=True)
    oauth = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth.get_authenticated_service()
    if not _has_write_scope(credentials):
        raise RuntimeError("YouTube OAuth token lacks write scope")
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(f"authenticated channel mismatch: {channel.youtube_channel_id}")
    receipts = []
    for video_id, publish_at in SCHEDULE.items():
        if datetime.fromisoformat(publish_at.replace("Z", "+00:00")) <= datetime.now(UTC):
            raise RuntimeError(f"{video_id}: publish time is not in the future")
        print(f"schedule: reading {video_id}", flush=True)
        response = await asyncio.to_thread(
            client.service.videos().list(part="status,processingDetails,snippet", id=video_id).execute
        )
        items = response.get("items", [])
        if len(items) != 1:
            raise RuntimeError(f"{video_id}: status not found")
        status = items[0].get("status", {})
        if status.get("publishAt") == publish_at and status.get("privacyStatus") == "private":
            print(f"schedule: already verified {video_id}", flush=True)
        else:
            update_status = {"privacyStatus": "private", "publishAt": publish_at}
            if "selfDeclaredMadeForKids" in status:
                update_status["selfDeclaredMadeForKids"] = status["selfDeclaredMadeForKids"]
            print(f"schedule: updating {video_id} -> {publish_at}", flush=True)
            await asyncio.to_thread(
                client.service.videos().update(
                    part="status", body={"id": video_id, "status": update_status}
                ).execute
            )
        actual = None
        for attempt in range(12):
            check = await asyncio.to_thread(
                client.service.videos().list(part="status,processingDetails", id=video_id).execute
            )
            if check.get("items"):
                actual = check["items"][0].get("status", {})
                if actual.get("privacyStatus") == "private" and actual.get("publishAt") == publish_at:
                    break
            if attempt < 11:
                await asyncio.sleep(5)
        if not actual or actual.get("privacyStatus") != "private" or actual.get("publishAt") != publish_at:
            raise RuntimeError(f"{video_id}: readback mismatch {actual}")
        receipts.append({"video_id": video_id, "publish_at": publish_at, "privacy": actual.get("privacyStatus")})
        RESULT.parent.mkdir(parents=True, exist_ok=True)
        RESULT.write_text(
            json.dumps({"status": "PARTIAL_VERIFIED", "receipts": receipts}, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"schedule: VERIFIED {video_id}", flush=True)
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps({"status":"VERIFIED","receipts":receipts}, indent=2) + "\n", encoding="utf-8")
    print("VERIFIED", len(receipts), "scheduled Shorts")

try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("schedule_verified_shorts_2026_11_14.py", supported="Schedule changes must use a registered OrderLedger order and Gateway schedule operation.")

