"""Apply the GT7 thumbnail to tx9uzeeTlDs and verify via dHash readback.

Owner's explicit authorization already covers this video (2026-11-16: "Pode
fazer tudo com o vidiq e publicar e alterar as informações").
"""
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

VIDEO_ID = "tx9uzeeTlDs"
THUMB = Path("storage/working/live_optimizations/2026-11-16_gt7/thumb-gt7-v1.jpg")


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    await client.set_thumbnail(VIDEO_ID, str(THUMB))

    import urllib.request

    from src.infrastructure.imaging.io import load_rgb
    from src.infrastructure.imaging.metrics import dhash, hash_distance

    details = await client.get_video_details(VIDEO_ID)
    thumb_url = ((details.get("thumbnails") or {}).get("maxres") or (details.get("thumbnails") or {}).get("high") or {}).get("url")
    distance = None
    if thumb_url:
        with urllib.request.urlopen(thumb_url, timeout=15) as resp:  # noqa: S310
            remote_bytes = resp.read()
        remote_hash = dhash(load_rgb(remote_bytes))
        local_hash = dhash(load_rgb(str(THUMB)))
        distance = hash_distance(local_hash, remote_hash)

    result = {"video_id": VIDEO_ID, "thumbnail_path": str(THUMB), "dhash_distance": distance}
    print(json.dumps(result, indent=2))

    changeset_path = Path(f"storage/changesets/{VIDEO_ID}_changeset.json")
    changeset = json.loads(changeset_path.read_text())
    changeset["thumbnail_applied_at"] = __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat()
    changeset["thumbnail_dhash_distance"] = distance
    changeset["after"]["thumbnail_path"] = str(THUMB)
    changeset_path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_gt7_thumbnail.py", supported="Historical thumbnail updates must be reissued as a reviewed package and applied through the Gateway.")

