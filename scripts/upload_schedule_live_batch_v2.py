#!/usr/bin/env python3
"""Upload the verified live cuts privately and schedule them on YouTube."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider


BASE = Path(Path.home(), "Projects/YouTube-Automation-System/storage/live_capture/3MS_q0ZoDrM")
OUT = BASE / "montage_segments"

TAGS_SHORT = [
    "Arma Reforger", "Arma Reforger gameplay", "Arma Reforger PS5",
    "gameplay", "milsim", "tactical shooter", "military gameplay",
    "combate urbano", "shorts", "BertoRCSBPlays",
]
TAGS_LONG = [
    "Arma Reforger", "Arma Reforger gameplay", "Arma Reforger PS5",
    "gameplay militar", "milsim", "tactical shooter", "combate urbano",
    "combate tático", "BertoRCSBPlays",
]

SHORT_DESCRIPTION = (
    "Combate tático no ARMA Reforger PS5: ação, pressão e comunicação em equipe.\n\n"
    "Inscreva-se para mais gameplay militar, milsim e momentos das lives.\n\n"
    "#ArmaReforger #Gameplay #Milsim #Shorts"
)
LONG_DESCRIPTION = (
    "Combate intenso no ARMA Reforger PS5, com avanço sob fogo, posicionamento, troca de tiros "
    "e ação em equipe. A edição começa com um gancho de combate e remove a abertura sem ação.\n\n"
    "Inscreva-se para acompanhar mais gameplay militar, milsim e operações no ARMA Reforger.\n\n"
    "#ArmaReforger #Gameplay #Milsim #PS5"
)

ITEMS = [
    ("short_01_000646_000912.mp4", "COMBATE URBANO INTENSO NO ARMA REFORGER #shorts", "2026-11-08T18:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("short_02_000955_001110.mp4", "TIROS E PRESSÃO NO ARMA REFORGER #shorts", "2026-11-08T19:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("short_03_001755_001828.mp4", "ATAQUE RÁPIDO NO ARMA REFORGER #shorts", "2026-11-08T20:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("short_04_005617_005636.mp4", "UM MOMENTO DECISIVO NO ARMA REFORGER #shorts", "2026-11-08T21:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("long_combate_dlc_rally.mp4", "31 MINUTOS DE COMBATE INTENSO NO ARMA REFORGER | PS5", "2026-11-08T22:00:00-03:00", LONG_DESCRIPTION, TAGS_LONG),
    ("short_05_011523_011804.mp4", "COMBATE TÁTICO E AVANÇO SOB FOGO #shorts", "2026-11-09T12:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("short_corrida_022016_022536.mp4", "CARROS FORA DE CONTROLE NA DLC RALLY | ARMA REFORGER #shorts", "2026-11-09T17:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
    ("short_montagem_combate.mp4", "O MESMO COMBATE EM UMA SEQUÊNCIA INTENSA | ARMA REFORGER #shorts", "2026-11-09T20:00:00-03:00", SHORT_DESCRIPTION, TAGS_SHORT),
]

EXISTING = {"short_01_000646_000912.mp4": "xjyOaN_mDmQ"}


async def wait_processing(client: YouTubeClient, video_id: str) -> None:
    for _ in range(60):
        status = await client.get_video_status(video_id)
        if status.get("processing_status") == "succeeded":
            return
        if status.get("processing_status") == "failed":
            raise RuntimeError(f"YouTube processing failed for {video_id}: {status}")
        await asyncio.sleep(20)
    raise TimeoutError(f"YouTube processing timeout for {video_id}")


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    print(json.dumps({"channel_id": channel.youtube_channel_id, "channel": channel.name}, ensure_ascii=False), flush=True)

    for filename, title, local_time, description, tags in ITEMS:
        path = OUT / filename
        if not path.is_file():
            raise FileNotFoundError(path)
        video_id = EXISTING.get(filename)
        if not video_id:
            video_id = await client.upload_video(
                file_path=str(path), title=title, description=description, tags=tags,
                category_id="20", privacy_status="private",
                default_language="pt-BR", default_audio_language="pt-BR",
            )
        await wait_processing(client, video_id)
        publish_at = datetime.fromisoformat(local_time).astimezone(UTC).isoformat().replace("+00:00", "Z")
        current = await asyncio.to_thread(client.service.videos().list(part="status", id=video_id).execute)
        current_item = current.get("items", [])[0]
        if current_item.get("status", {}).get("privacyStatus") != "private":
            raise RuntimeError(f"refusing to schedule non-private video {video_id}")
        await asyncio.to_thread(client.service.videos().update(
            part="status",
            body={"id": video_id, "status": {"privacyStatus": "private", "publishAt": publish_at}},
        ).execute)
        status = {}
        for _ in range(12):
            readback = await asyncio.to_thread(client.service.videos().list(part="status,snippet", id=video_id).execute)
            item = readback.get("items", [])[0]
            status = item.get("status", {})
            if status.get("privacyStatus") == "private" and status.get("publishAt") == publish_at:
                break
            await asyncio.sleep(5)
        if status.get("privacyStatus") != "private" or status.get("publishAt") != publish_at:
            raise RuntimeError(f"schedule readback mismatch for {video_id}: {status}")
        print(json.dumps({
            "file": filename, "video_id": video_id, "title": title,
            "scheduled_local": local_time, "scheduled_utc": publish_at,
            "privacy": status.get("privacyStatus"), "status": "scheduled",
        }, ensure_ascii=False), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("upload_schedule_live_batch_v2.py", supported="Historical upload and schedule batches have no current OrderLedger package; reprepare through the canonical session CLI.")

