import asyncio
import json
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

MAP = {
    "DSN0vgfAGf0": "storage/working/shorts_thumbs_2026-11-16/c1_final.jpg",
    "MfDLrxo2wds": "storage/working/shorts_thumbs_2026-11-16/c2_final.jpg",
    "nzHskOh0CBc": "storage/working/shorts_thumbs_2026-11-16/c3_final.jpg",
}


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)

    import urllib.request

    from src.infrastructure.imaging.io import load_rgb
    from src.infrastructure.imaging.metrics import dhash, hash_distance

    results = {}
    for video_id, thumb_path in MAP.items():
        await client.set_thumbnail(video_id, thumb_path)
        details = await client.get_video_details(video_id)
        thumb_url = ((details.get("thumbnails") or {}).get("maxres") or (details.get("thumbnails") or {}).get("high") or {}).get("url")
        distance = None
        if thumb_url:
            with urllib.request.urlopen(thumb_url, timeout=15) as resp:  # noqa: S310
                remote_bytes = resp.read()
            remote_hash = dhash(load_rgb(remote_bytes))
            local_hash = dhash(load_rgb(thumb_path))
            distance = hash_distance(local_hash, remote_hash)
        results[video_id] = {"thumb": thumb_path, "dhash_distance": distance}
        print(video_id, "->", thumb_path, "dhash_distance=", distance)
    Path("storage/working/shorts_thumbs_2026-11-16/apply_result.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_shorts_thumbnails.py", supported="Historical thumbnail changes must be reissued as reviewed packages and applied through the Gateway.")

