#!/usr/bin/env python3
"""Upload approved live-cut media privately and schedule it on YouTube."""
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

ITEMS = [
    ("video_combate_0110_0136.mp4", "26 MINUTOS DE COMBATE URBANO NO ARMA REFORGER", "2026-11-08T19:00:00-03:00"),
    ("short_H_urbano.mp4", "COMBATE URBANO INTENSO NO ARMA REFORGER #shorts", "2026-11-09T12:00:00-03:00"),
    ("short_I_mira.mp4", "MIRA, MOVIMENTO E TENSÃO NO ARMA REFORGER #shorts", "2026-11-09T17:00:00-03:00"),
    ("short_J_avanco.mp4", "AVANÇO SOB FOGO NO ARMA REFORGER #shorts", "2026-11-09T20:00:00-03:00"),
    ("short_K_sniper.mp4", "SNIPER EM POSIÇÃO NO ARMA REFORGER #shorts", "2026-11-10T12:00:00-03:00"),
    ("seg_G_0048_0052.mp4", "FUMAÇA, TIROS E COMBATE URBANO NO ARMA REFORGER #shorts", "2026-11-10T17:00:00-03:00"),
    ("montagem_combate_01.mp4", "DOIS ABATES E UM TIRO DE SNIPER | ARMA REFORGER", "2026-11-10T20:00:00-03:00"),
    ("seg_F_corrida.mp4", "CARRO FORA DE CONTROLE NO ARMA REFORGER #shorts", "2026-11-11T12:00:00-03:00"),
    ("seg_E_comedia.mp4", "A COMÉDIA NO ACAMPAMENTO | ARMA REFORGER #shorts", "2026-11-11T17:00:00-03:00"),
]
EXISTING = {"video_combate_0110_0136.mp4": "TJlZCD-DrOU", "short_H_urbano.mp4": "CAn9vFaA9Pw"}

DESCRIPTION = (
    "Gameplay tático de ARMA Reforger no PS5, com combate, movimento e comunicação em equipe.\n\n"
    "Inscreva-se para mais gameplay militar, milsim e momentos da live.\n\n"
    "#armareforger #gameplay #milsim #gaming #shorts"
)
TAGS = ["Arma Reforger", "Arma Reforger gameplay", "Arma Reforger PS5", "gameplay", "milsim", "tactical shooter", "military gameplay", "gaming shorts", "combate urbano", "BertoRCSBPlays"]


async def main() -> None:
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    print(json.dumps({"channel_id": channel.youtube_channel_id, "channel": channel.name}, ensure_ascii=False), flush=True)
    for filename, title, local_time in ITEMS:
        path = OUT / filename
        if not path.is_file():
            print(json.dumps({"file": filename, "status": "missing"}), flush=True)
            continue
        video_id = EXISTING.get(filename)
        if not video_id:
            video_id = await client.upload_video(
                file_path=str(path), title=title, description=DESCRIPTION,
                tags=TAGS, category_id="20", privacy_status="private",
                default_language="pt-BR", default_audio_language="pt-BR",
            )
        for _ in range(40):
            check = await client.get_video_status(video_id)
            if check.get("processing_status") == "succeeded":
                break
            if check.get("processing_status") == "failed":
                raise RuntimeError(f"YouTube processing failed for {video_id}: {check}")
            print(json.dumps({"file": filename, "video_id": video_id, "processing": check.get("processing_status")}, ensure_ascii=False), flush=True)
            await asyncio.sleep(30)
        else:
            raise TimeoutError(f"YouTube processing timeout for {video_id}")
        publish_at = datetime.fromisoformat(local_time).astimezone(UTC).isoformat().replace("+00:00", "Z")
        current = await asyncio.to_thread(client.service.videos().list(part="status", id=video_id).execute)
        item = current.get("items", [])[0]
        if item.get("status", {}).get("privacyStatus") != "private":
            raise RuntimeError(f"refusing to schedule non-private video {video_id}")
        await asyncio.to_thread(client.service.videos().update(part="status", body={"id": video_id, "status": {"privacyStatus": "private", "publishAt": publish_at}}).execute)
        actual = None
        for _ in range(6):
            verified = await asyncio.to_thread(client.service.videos().list(part="status", id=video_id).execute)
            actual = verified.get("items", [])[0].get("status", {}).get("publishAt")
            if actual == publish_at:
                break
            await asyncio.sleep(5)
        if actual != publish_at:
            raise RuntimeError(f"schedule readback mismatch for {video_id}: {actual}")
        print(json.dumps({"file": filename, "video_id": video_id, "title": title, "scheduled_local": local_time, "scheduled_utc": publish_at, "status": "scheduled"}, ensure_ascii=False), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("upload_schedule_live_batch.py", supported="Historical upload and schedule batches have no current OrderLedger package; reprepare through the canonical session CLI.")

