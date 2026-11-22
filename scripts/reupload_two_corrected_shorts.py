#!/usr/bin/env python3
"""Upload the two corrected <3-minute vertical videos and restore their slots."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider


EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"
STATE_PATH = Path(
    "storage/working/arma_reforger_short_fix_2026-11-08/reupload_state.json"
)
ITEMS = (
    {
        "source_video_id": "vjSEtPSQ9M8",
        "file": "storage/working/arma_reforger_short_fix_2026-11-08/short_corrida_178s.mp4",
        "publish_at": "2026-11-09T20:00:00Z",
        "scheduled_local": "2026-11-09 17:00 America/Sao_Paulo",
    },
    {
        "source_video_id": "MKov0a_xup0",
        "file": "storage/working/arma_reforger_short_fix_2026-11-08/short_montagem_combate_178s.mp4",
        "publish_at": "2026-11-09T23:00:00Z",
        "scheduled_local": "2026-11-09 20:00 America/Sao_Paulo",
    },
)


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"schema_version": 1, "items": {}}
    value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("items"), dict):
        raise RuntimeError(f"invalid state file: {STATE_PATH}")
    return value


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(STATE_PATH)


async def main() -> None:
    credentials = await YouTubeOAuthClient(
        get_secret_provider()
    ).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            f"authenticated channel mismatch: {channel.youtube_channel_id}"
        )

    state = load_state()
    for spec in ITEMS:
        source_id = str(spec["source_video_id"])
        source_response = await asyncio.to_thread(
            client.service.videos()
            .list(part="snippet,status", id=source_id)
            .execute
        )
        source_items = source_response.get("items", [])
        if not source_items:
            raise RuntimeError(f"source video not found: {source_id}")
        source = source_items[0]
        snippet = source.get("snippet", {})
        media_path = Path(str(spec["file"]))
        if not media_path.is_file():
            raise FileNotFoundError(media_path)

        item_state = state["items"].get(source_id, {})
        new_video_id = str(item_state.get("new_video_id") or "")
        if not new_video_id:
            new_video_id = await client.upload_video(
                file_path=str(media_path),
                title=str(snippet.get("title") or ""),
                description=str(snippet.get("description") or ""),
                tags=[str(tag) for tag in snippet.get("tags", [])],
                category_id=str(snippet.get("categoryId") or "20"),
                privacy_status="private",
                default_language=str(snippet.get("defaultLanguage") or "pt-BR"),
                default_audio_language=str(
                    snippet.get("defaultAudioLanguage") or "pt-BR"
                ),
            )
            item_state = {
                "source_video_id": source_id,
                "new_video_id": new_video_id,
                "file": str(media_path),
                "uploaded_at": datetime.now(UTC).isoformat(),
                "scheduled_local": spec["scheduled_local"],
                "publish_at": spec["publish_at"],
            }
            state["items"][source_id] = item_state
            save_state(state)
            print(
                json.dumps(
                    {
                        "event": "uploaded_private",
                        "source_video_id": source_id,
                        "new_video_id": new_video_id,
                    }
                ),
                flush=True,
            )

        current: dict[str, Any] = {}
        for attempt in range(90):
            current_response = await asyncio.to_thread(
                client.service.videos()
                .list(
                    part="snippet,status,contentDetails,processingDetails",
                    id=new_video_id,
                )
                .execute
            )
            current_items = current_response.get("items", [])
            if not current_items:
                raise RuntimeError(f"new upload disappeared: {new_video_id}")
            current = current_items[0]
            upload_status = current.get("status", {}).get("uploadStatus")
            processing_status = current.get("processingDetails", {}).get(
                "processingStatus"
            )
            duration = current.get("contentDetails", {}).get("duration")
            print(
                json.dumps(
                    {
                        "event": "processing",
                        "new_video_id": new_video_id,
                        "attempt": attempt + 1,
                        "upload_status": upload_status,
                        "processing_status": processing_status,
                        "duration": duration,
                    }
                ),
                flush=True,
            )
            if processing_status == "failed":
                raise RuntimeError(f"YouTube processing failed: {new_video_id}")
            if upload_status == "processed" and processing_status == "succeeded":
                break
            await asyncio.sleep(10)
        else:
            raise TimeoutError(
                f"YouTube processing did not finish in time: {new_video_id}"
            )

        status = dict(current.get("status", {}))
        duration = current.get("contentDetails", {}).get("duration")
        if status.get("privacyStatus") != "private":
            raise RuntimeError(
                f"refusing to schedule non-private video {new_video_id}: {status}"
            )
        verified: dict[str, Any] = {}
        verified_status: dict[str, Any] = {}
        for schedule_attempt in range(12):
            latest_response = await asyncio.to_thread(
                client.service.videos()
                .list(part="status", id=new_video_id)
                .execute
            )
            latest_status = dict(
                latest_response.get("items", [])[0].get("status", {})
            )
            latest_status["privacyStatus"] = "private"
            latest_status["publishAt"] = spec["publish_at"]
            await asyncio.to_thread(
                client.service.videos()
                .update(
                    part="status",
                    body={"id": new_video_id, "status": latest_status},
                )
                .execute
            )
            await asyncio.sleep(3)
            verified_response = await asyncio.to_thread(
                client.service.videos()
                .list(part="snippet,status,contentDetails", id=new_video_id)
                .execute
            )
            verified = verified_response.get("items", [])[0]
            verified_status = verified.get("status", {})
            print(
                json.dumps(
                    {
                        "event": "schedule_attempt",
                        "new_video_id": new_video_id,
                        "attempt": schedule_attempt + 1,
                        "privacy": verified_status.get("privacyStatus"),
                        "publish_at": verified_status.get("publishAt"),
                    }
                ),
                flush=True,
            )
            if (
                verified_status.get("privacyStatus") == "private"
                and verified_status.get("publishAt") == spec["publish_at"]
            ):
                break
            await asyncio.sleep(5)
        else:
            raise RuntimeError(
                f"schedule readback mismatch for {new_video_id}: "
                f"{verified_status}"
            )
        item_state["verified_at"] = datetime.now(UTC).isoformat()
        item_state["remote_duration"] = verified.get("contentDetails", {}).get(
            "duration"
        )
        item_state["privacy_status"] = verified_status.get("privacyStatus")
        item_state["publish_at"] = verified_status.get("publishAt")
        save_state(state)
        print(
            json.dumps(
                {
                    "event": "scheduled_verified",
                    "source_video_id": source_id,
                    "new_video_id": new_video_id,
                    "title": verified.get("snippet", {}).get("title"),
                    "duration_before_schedule": duration,
                    "remote_duration": item_state["remote_duration"],
                    "privacy": item_state["privacy_status"],
                    "publish_at": item_state["publish_at"],
                    "scheduled_local": spec["scheduled_local"],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("reupload_two_corrected_shorts.py", supported="This script replaces remote videos and may delete originals; delete is not a Gateway operation.")

