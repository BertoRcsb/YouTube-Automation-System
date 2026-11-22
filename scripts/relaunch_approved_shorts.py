#!/usr/bin/env python3
"""Relaunch approved Shorts with a private-upload verification gate.

This is intentionally a one-off, auditable operation for the three approved
relaunches.  It uploads and verifies every replacement as private before
deleting any original.  Each original is deleted only immediately before its
verified replacement becomes public.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient


WORK = ROOT / "storage/working/relaunch_approved_shorts_2026-11-11"
STATE_PATH = WORK / "state.json"

COMMON_TAGS = [
    "arma reforger", "arma reforger ps5", "arma reforger brasil",
    "arma reforger gameplay", "arma reforger shorts", "j4ckass", "milsim",
    "jogos de guerra ps5",
]

TARGETS = [
    {
        "old_id": "2sp-NT9ZBeM",
        "file": ROOT / "storage/incoming/vod/2sp-NT9ZBeM/source.mp4",
        "title": "ARMA REFORGER PS5: INVADIMOS A VILA SOB FOGO INIMIGO #Shorts",
        "description": """Arma Reforger no PS5: avançamos pela vila sob fogo inimigo em uma missão tensa no servidor J4CKASS.

Gameplay de Arma Reforger com combate de infantaria, movimentação tática e confronto nas casas.

🔴 Lives todos os dias às 21h (horário de Brasília).
Inscreva-se para mais clips de Arma Reforger no PS5.

#ArmaReforger #ArmaReforgerPS5 #J4CKASS #Shorts""",
        "tags": COMMON_TAGS + ["arma reforger combate", "arma reforger infantaria"],
    },
    {
        "old_id": "LmvlDRFhbUw",
        "file": ROOT / "storage/incoming/vod/LmvlDRFhbUw/source.mp4",
        "title": "ARMA REFORGER PS5: CORRIDA NOTURNA PELA VILA #Shorts",
        "description": """Arma Reforger no PS5: uma corrida pela vila que atravessou o dia e entrou na noite no servidor J4CKASS.

Gameplay com veículo, estrada, perseguição e a tensão de atravessar o mapa sem saber o que vem pela frente.

🔴 Lives todos os dias às 21h (horário de Brasília).
Inscreva-se para mais clips de Arma Reforger no PS5.

#ArmaReforger #ArmaReforgerPS5 #J4CKASS #Shorts""",
        "tags": COMMON_TAGS + ["arma reforger veiculo", "corrida arma reforger"],
    },
    {
        "old_id": "-dQeS8XwGVU",
        "file": ROOT / "storage/incoming/vod/-dQeS8XwGVU/source.mp4",
        "title": "ARMA REFORGER PS5: SAÍMOS DA ESTRADA EM PLENA FUGA #Shorts",
        "description": """Arma Reforger no PS5: a fuga saiu da estrada e a missão mudou completamente no servidor J4CKASS.

Gameplay com veículo, deslocamento tático e combate em terreno aberto no Arma Reforger.

🔴 Lives todos os dias às 21h (horário de Brasília).
Inscreva-se para mais clips de Arma Reforger no PS5.

#ArmaReforger #ArmaReforgerPS5 #J4CKASS #Shorts""",
        "tags": COMMON_TAGS + ["arma reforger veiculo", "fuga arma reforger"],
    },
]

# These were created by the first private-only phase.  A readback quirk for
# ``snippet.tags`` interrupted the operation before any old video was deleted;
# resuming must never upload duplicate replacements.
EXISTING_REPLACEMENTS = {
    "2sp-NT9ZBeM": "Dger2Xm15rw",
    "LmvlDRFhbUw": "jHH4vv2tfC4",
    "-dQeS8XwGVU": "FCLc60EmCNA",
}


def save(state: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")


def best_thumbnail(details: dict) -> str:
    thumbs = details.get("thumbnails", {})
    for key in ("maxres", "standard", "high", "medium", "default"):
        url = thumbs.get(key, {}).get("url")
        if url:
            return str(url)
    raise RuntimeError("Original has no reusable thumbnail URL")


async def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    state: dict = {"started_at": datetime.now(UTC).isoformat(), "targets": []}
    save(state)

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)

    # Phase 1: upload and verify all replacements while originals remain public.
    prepared: list[dict] = []
    for target in TARGETS:
        metadata_response: dict = {}
        old = await client.get_video_details(target["old_id"])
        if old.get("privacy_status") != "public":
            raise RuntimeError(f"Original {target['old_id']} is not public; refusing relaunch")
        if not target["file"].is_file():
            raise RuntimeError(f"Missing preserved source: {target['file']}")

        thumb_path = WORK / f"{target['old_id']}.jpg"
        with urlopen(best_thumbnail(old), timeout=30) as response:
            thumb_path.write_bytes(response.read())

        new_id = EXISTING_REPLACEMENTS.get(target["old_id"])
        if new_id is None:
            new_id = await client.upload_video(
                file_path=str(target["file"]),
                title=target["title"],
                description=target["description"],
                tags=target["tags"],
                category_id="20",
                privacy_status="private",
                default_language="pt-BR",
                default_audio_language="pt-BR",
            )
            await client.set_thumbnail(new_id, str(thumb_path))
        else:
            # Re-assert the approved metadata on the already-private upload.
            # This is idempotent and avoids another upload after a readback
            # interruption.
            metadata_response = await client.update_video_metadata(
                new_id, target["title"], target["description"], target["tags"],
                category_id="20", default_language="pt-BR", default_audio_language="pt-BR",
            )
        new = await client.get_video_details(new_id)
        observed_tags = new.get("tags") or metadata_response.get("snippet", {}).get("tags", [])
        verified = (
            new.get("privacy_status") == "private"
            and new.get("title") == target["title"]
            and new.get("description") == target["description"]
            and set(target["tags"]).issubset(set(observed_tags or []))
        )
        item = {
            "old_id": target["old_id"], "new_id": new_id,
            "source": str(target["file"]), "thumbnail": str(thumb_path),
            "private_verified": verified, "old_deleted": False, "new_public": False,
        }
        state["targets"].append(item)
        save(state)
        if not verified:
            raise RuntimeError(f"Private verification failed for replacement {new_id}")
        prepared.append({**target, **item})

    # Phase 2: replace one-by-one.  The new private upload exists before an
    # original is deleted; public visibility follows immediately after deletion.
    for item in prepared:
        await asyncio.to_thread(client.service.videos().delete(id=item["old_id"]).execute)
        for saved in state["targets"]:
            if saved["old_id"] == item["old_id"]:
                saved["old_deleted"] = True
                saved["old_deleted_at"] = datetime.now(UTC).isoformat()
        save(state)

        await client.update_video_privacy(item["new_id"], "public")
        current = await client.get_video_details(item["new_id"])
        if current.get("privacy_status") != "public":
            raise RuntimeError(f"Replacement {item['new_id']} did not become public")
        for saved in state["targets"]:
            if saved["old_id"] == item["old_id"]:
                saved["new_public"] = True
                saved["new_public_at"] = datetime.now(UTC).isoformat()
        save(state)

    state["completed_at"] = datetime.now(UTC).isoformat()
    state["status"] = "RELAUNCH_COMPLETE"
    save(state)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("relaunch_approved_shorts.py", supported="This script replaces and deletes remote videos and promotes replacements publicly; neither delete nor public promotion is a Gateway operation.")

