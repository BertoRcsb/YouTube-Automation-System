#!/usr/bin/env python3
"""Schedule already-uploaded private Shorts after an explicit approval.

This bridge deliberately supports the documented, explicit exception in which
the creator elects to publish without YouTube Studio's Related video field.
It never changes a non-private video and verifies every schedule read back.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import _has_write_scope, get_secret_provider


EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"


def load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def write_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def utc_iso(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("publish time must include timezone")
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


async def run(args: argparse.Namespace) -> None:
    approval_path = Path(args.approval).resolve()
    changeset_path = Path(args.changeset).resolve()
    approval = load(approval_path)
    changeset = load(changeset_path)
    if approval.get("approved") is not True:
        raise RuntimeError("publication approval is not affirmative")
    # O uploader ja amarra a aprovacao ao payload aprovado; o agendador aceitava
    # qualquer arquivo com approved=true, o que permitia agendar com a aprovacao
    # de outro pacote. Agora os dois lados exigem o mesmo hash.
    expected_payload = str(changeset.get("payload_sha256") or "").strip()
    if not expected_payload:
        raise RuntimeError("changeset does not record payload_sha256")
    if str(approval.get("payload_sha256") or "").strip() != expected_payload:
        raise RuntimeError("approval does not match the changeset payload")
    if changeset.get("status") not in {
        "UPLOADED_PRIVATE_READY_TO_SCHEDULE",
        "UPLOADED_PRIVATE_READY_TO_SCHEDULE_WITHOUT_RELATED_VIDEO",
    }:
        raise RuntimeError("changeset is not ready for scheduling")

    progress_path = changeset_path.with_name("publication_schedule_progress.json")
    progress = load(progress_path) if progress_path.exists() else {
        "schema_version": 1,
        "remote_writes": 0,
        "items": {},
    }

    oauth = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth.get_authenticated_service()
    if not _has_write_scope(credentials):
        raise RuntimeError("YouTube OAuth token lacks write scope")
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(f"authenticated channel mismatch: {channel.youtube_channel_id}")

    state_dir = changeset_path.parent
    for item in changeset["publication_plan"]:
        candidate_id = str(item["candidate_id"])
        state = load(state_dir / f"private_upload_state.{candidate_id}.json")
        video_id = str(state.get("video_id") or "")
        if not video_id:
            raise RuntimeError(f"missing uploaded video ID for {candidate_id}")
        publish_at = utc_iso(str(item["publish_at_utc"]))
        if datetime.fromisoformat(publish_at.replace("Z", "+00:00")) <= datetime.now(UTC):
            raise RuntimeError(f"publish time is no longer in the future: {candidate_id}")

        current = client.service.videos().list(
            part="status,processingDetails,snippet", id=video_id
        ).execute().get("items", [])
        if not current:
            raise RuntimeError(f"video not found: {video_id}")
        remote = current[0]
        status = remote.get("status", {})
        processing = remote.get("processingDetails", {})
        if status.get("privacyStatus") != "private":
            raise RuntimeError(f"refusing non-private video: {video_id}")
        if processing.get("processingStatus") != "succeeded":
            raise RuntimeError(f"processing is not complete: {video_id}")
        if processing.get("processingFailureReason"):
            raise RuntimeError(f"processing failed: {video_id}")

        status_update = {"privacyStatus": "private", "publishAt": publish_at}
        if "selfDeclaredMadeForKids" in status:
            status_update["selfDeclaredMadeForKids"] = status["selfDeclaredMadeForKids"]
        client.service.videos().update(
            part="status", body={"id": video_id, "status": status_update}
        ).execute()

        verified = None
        for _ in range(12):
            verified_items = client.service.videos().list(
                part="status,processingDetails,snippet", id=video_id
            ).execute().get("items", [])
            if verified_items:
                verified = verified_items[0]
                if verified.get("status", {}).get("publishAt") == publish_at:
                    break
            await asyncio.sleep(5)
        if not verified or verified.get("status", {}).get("publishAt") != publish_at:
            raise RuntimeError(f"schedule verification failed: {video_id}")
        if verified.get("status", {}).get("privacyStatus") != "private":
            raise RuntimeError(f"scheduled video is not private: {video_id}")

        state.update({
            "status": "SCHEDULED",
            "publication_authorized": True,
            "scheduled_at": item["publish_at_local"],
            "scheduled_at_utc": publish_at,
            "related_video_id": state.get("related_video_id"),
            "schedule_verified_at": datetime.now(UTC).isoformat(),
            "remote_schedule": {
                "video_id": video_id,
                "privacy_status": verified.get("status", {}).get("privacyStatus"),
                "publish_at": verified.get("status", {}).get("publishAt"),
                "processing_status": verified.get("processingDetails", {}).get("processingStatus"),
            },
        })
        write_atomic(state_dir / f"private_upload_state.{candidate_id}.json", state)
        progress["remote_writes"] = int(progress.get("remote_writes", 0)) + 1
        progress["items"][candidate_id] = {
            "video_id": video_id,
            "title": item["title"],
            "publish_at_local": item["publish_at_local"],
            "publish_at_utc": publish_at,
            "privacy_status": "private",
            "verified_at": state["schedule_verified_at"],
        }
        write_atomic(progress_path, progress)
        print(json.dumps(progress["items"][candidate_id], ensure_ascii=False), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--approval", required=True)
    parser.add_argument("--changeset", required=True)
    args = parser.parse_args()
    asyncio.run(run(args))


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("schedule_approved_live_shorts.py", supported="Schedule changes must use a registered OrderLedger order and Gateway schedule operation.")

