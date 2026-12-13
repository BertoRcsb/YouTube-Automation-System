import asyncio
import json
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

IDS = ["QZlgmm4XSOk", "NG5xR7MA8tk", "YxwPE9t8ytY", "BKhMDqX7a9g"]
OUT = Path("storage/working/shorts_unlisted_2026-11-13.json")


async def main() -> None:
    oauth = YouTubeOAuthClient(get_secret_provider())
    client = YouTubeClient(await oauth.get_authenticated_service())
    results = []
    for video_id in IDS:
        before = await client.get_video_details(video_id)
        if before.get("privacy_status") != "private":
            raise RuntimeError(f"{video_id}: expected private, got {before.get('privacy_status')}")
        await client.update_video_privacy(video_id, "unlisted")
        after = await client.get_video_details(video_id)
        if after.get("privacy_status") != "unlisted":
            raise RuntimeError(f"{video_id}: readback failed: {after.get('privacy_status')}")
        results.append({"video_id": video_id, "before": before, "after": after})
    OUT.write_text(json.dumps({"status": "VERIFIED", "videos": results}, ensure_ascii=False, indent=2) + "\n")
    print(f"VERIFIED {len(results)} Shorts as unlisted")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("set_shorts_unlisted_2026_11_13.py", supported="Direct privacy changes are not a Gateway operation.")

