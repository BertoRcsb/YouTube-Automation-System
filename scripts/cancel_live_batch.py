#!/usr/bin/env python3
import asyncio
import json

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider

PREFIXES = (
    "26 MINUTOS DE COMBATE URBANO",
    "COMBATE URBANO INTENSO",
    "MIRA, MOVIMENTO E TENSÃO",
    "AVANÇO SOB FOGO",
    "SNIPER EM POSIÇÃO",
    "FUMAÇA, TIROS E COMBATE URBANO",
    "DOIS ABATES E UM TIRO DE SNIPER",
    "CARRO FORA DE CONTROLE",
    "A COMÉDIA NO ACAMPAMENTO",
)


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    uploads, _ = await client.list_channel_videos(channel.uploads_playlist_id)
    found = []
    for video in uploads:
        if any(video.title.startswith(prefix) for prefix in PREFIXES):
            found.append(video.youtube_video_id)
    for video_id in found:
        current = await asyncio.to_thread(client.service.videos().list(part="snippet,status", id=video_id).execute)
        item = current.get("items", [])[0]
        title = item.get("snippet", {}).get("title", "")
        await asyncio.to_thread(client.service.videos().update(part="status", body={"id": video_id, "status": {"privacyStatus": "private", "publishAt": None}}).execute)
        verified = await asyncio.to_thread(client.service.videos().list(part="status,snippet", id=video_id).execute)
        status = verified.get("items", [])[0].get("status", {})
        print(json.dumps({"video_id": video_id, "title": title, "privacy": status.get("privacyStatus"), "publishAt": status.get("publishAt")}, ensure_ascii=False), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("cancel_live_batch.py", supported="Unschedule/privacy changes are not a Gateway operation.")

