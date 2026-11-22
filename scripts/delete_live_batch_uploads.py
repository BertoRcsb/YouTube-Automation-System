#!/usr/bin/env python3
import asyncio
import json

from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider

VIDEO_IDS = [
    "ki1e_upiAxo", "CAn9vFaA9Pw",
]


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    from googleapiclient.discovery import build
    service = build("youtube", "v3", credentials=credentials)
    for video_id in VIDEO_IDS:
        current = await asyncio.to_thread(service.videos().list(part="snippet,status", id=video_id).execute)
        items = current.get("items", [])
        if not items:
            print(json.dumps({"video_id": video_id, "status": "not_found"}), flush=True)
            continue
        title = items[0].get("snippet", {}).get("title", "")
        if items[0].get("status", {}).get("privacyStatus") != "private":
            raise RuntimeError(f"refusing to delete non-private video {video_id}: {title}")
        await asyncio.to_thread(service.videos().delete(id=video_id).execute)
        check = await asyncio.to_thread(service.videos().list(part="id", id=video_id).execute)
        print(json.dumps({"video_id": video_id, "title": title, "status": "deleted" if not check.get("items") else "still_present"}, ensure_ascii=False), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("delete_live_batch_uploads.py", supported="Remote deletion is not represented by PublicationGateway.")
