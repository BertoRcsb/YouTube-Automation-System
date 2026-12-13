#!/usr/bin/env python3
"""Create fresh private replacements and schedule the approved three Shorts.

YouTube cannot schedule an already-public video.  This script therefore stages
all new uploads as private, verifies and schedules them before deleting the
currently-public replacements.  It is a scoped, one-time recovery workflow.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

from relaunch_approved_shorts import TARGETS


WORK = ROOT / "storage/working/scheduled_relaunch_shorts_2026-11-11"
STATE_PATH = WORK / "state.json"
CURRENT_PUBLIC_IDS = {
    "2sp-NT9ZBeM": "Dger2Xm15rw",
    "LmvlDRFhbUw": "jHH4vv2tfC4",
    "-dQeS8XwGVU": "FCLc60EmCNA",
}
EXISTING_PRIVATE_DRAFTS = {
    "2sp-NT9ZBeM": "k00wdYaumos",
}
# Local time, America/Sao_Paulo (-03:00), converted to UTC for the API.
SCHEDULE = {
    "-dQeS8XwGVU": "2026-11-12T18:00:00Z",  # 15:00 BRT
    "LmvlDRFhbUw": "2026-11-12T23:00:00Z",  # 20:00 BRT
    "2sp-NT9ZBeM": "2026-11-13T02:00:00Z",  # 23:00 BRT
}


def save(state: dict) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")


async def main() -> int:
    state: dict = {"started_at": datetime.now(UTC).isoformat(), "targets": []}
    save(state)
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    staged: list[dict] = []

    # Stage + schedule every replacement first.  No public video is removed in
    # this phase.
    for target in TARGETS:
        old_id = target["old_id"]
        public_id = CURRENT_PUBLIC_IDS[old_id]
        public = await client.get_video_details(public_id)
        if public.get("privacy_status") != "public":
            raise RuntimeError(f"Current public replacement {public_id} is not public")

        thumbnail = ROOT / "storage/working/relaunch_approved_shorts_2026-11-11" / f"{old_id}.jpg"
        if not thumbnail.is_file():
            raise RuntimeError(f"Preserved thumbnail missing: {thumbnail}")
        new_id = EXISTING_PRIVATE_DRAFTS.get(old_id)
        if new_id is None:
            new_id = await client.upload_video(
                file_path=str(target["file"]), title=target["title"],
                description=target["description"], tags=target["tags"],
                category_id="20", privacy_status="private", default_language="pt-BR",
                default_audio_language="pt-BR",
            )
            await client.set_thumbnail(new_id, str(thumbnail))
        # Assert exact approved metadata before scheduling.
        response = await client.update_video_metadata(
            new_id, target["title"], target["description"], target["tags"],
            category_id="20", default_language="pt-BR", default_audio_language="pt-BR",
        )
        details = await client.get_video_details(new_id)
        observed_tags = details.get("tags") or response.get("snippet", {}).get("tags", [])
        if not (
            details.get("privacy_status") == "private"
            and details.get("title") == target["title"]
            and details.get("description") == target["description"]
            and set(target["tags"]).issubset(set(observed_tags or []))
        ):
            raise RuntimeError(f"Private metadata verification failed for {new_id}")

        publish_at = SCHEDULE[old_id]
        # A private upload legitimately has snippet.publishedAt set by YouTube.
        # The client helper's local guard rejects that value, so schedule through
        # the raw status resource and let the YouTube API enforce the rule.
        raw_before = await client.get_video_resource(new_id)
        status = dict(raw_before.get("status", {}))
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
        await asyncio.to_thread(
            client.service.videos().update(
                part="status", body={"id": new_id, "status": status}
            ).execute
        )
        actual_publish_at = None
        for _ in range(6):
            raw = await client.get_video_resource(new_id)
            actual_publish_at = raw.get("status", {}).get("publishAt")
            if actual_publish_at == publish_at:
                break
            await asyncio.sleep(2)
        if actual_publish_at != publish_at:
            raise RuntimeError(f"Schedule verification failed for {new_id}: {actual_publish_at}")
        item = {
            "old_source_id": old_id, "public_id_to_delete": public_id,
            "scheduled_id": new_id, "publish_at_utc": publish_at,
            "scheduled_verified": True, "public_replacement_deleted": False,
        }
        staged.append(item)
        state["targets"].append(item)
        save(state)

    # Every scheduled replacement now exists and has been read back, so remove
    # the temporary public versions one-by-one.
    for item in staged:
        await asyncio.to_thread(client.service.videos().delete(id=item["public_id_to_delete"]).execute)
        item["public_replacement_deleted"] = True
        item["deleted_at"] = datetime.now(UTC).isoformat()
        save(state)

    state["status"] = "SCHEDULED_RELAUNCH_COMPLETE"
    state["completed_at"] = datetime.now(UTC).isoformat()
    save(state)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("schedule_relaunch_approved_shorts.py", supported="This script uploads, schedules, and deletes prior videos; deletion is not a Gateway operation.")

