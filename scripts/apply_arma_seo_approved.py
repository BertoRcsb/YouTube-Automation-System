#!/usr/bin/env python3
"""Apply the approved Arma Reforger SEO package and verify every field."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider


ROOT = Path("storage/working/arma_reforger_seo_2026-11-08")
PACKAGE_PATH = ROOT / "READY_FOR_REVIEW.json"
STATE_PATH = ROOT / "application_result.json"
EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def save_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def normalized_tags(value: Any) -> list[str]:
    return [str(item) for item in (value or [])]


def tags_equal(left: Any, right: Any) -> bool:
    return sorted(str(item).casefold() for item in (left or [])) == sorted(
        str(item).casefold() for item in (right or [])
    )


async def get_item(client: YouTubeClient, video_id: str) -> dict[str, Any]:
    response = await asyncio.to_thread(
        client.service.videos()
        .list(part="snippet,status,contentDetails", id=video_id)
        .execute
    )
    items = response.get("items", [])
    if not items:
        raise RuntimeError(f"video not found: {video_id}")
    return items[0]


def compare_snapshot(current: dict[str, Any], snapshot: dict[str, Any], video_id: str) -> list[str]:
    current_snippet = current.get("snippet", {})
    current_status = current.get("status", {})
    problems: list[str] = []
    expected = {
        "title": snapshot.get("title"),
        "description": snapshot.get("description"),
        "tags": normalized_tags(snapshot.get("tags")),
        "categoryId": str(snapshot.get("categoryId") or ""),
        "defaultLanguage": snapshot.get("defaultLanguage"),
        "defaultAudioLanguage": snapshot.get("defaultAudioLanguage"),
        "privacyStatus": snapshot.get("privacyStatus"),
    }
    actual = {
        "title": current_snippet.get("title"),
        "description": current_snippet.get("description"),
        "tags": normalized_tags(current_snippet.get("tags")),
        "categoryId": str(current_snippet.get("categoryId") or ""),
        "defaultLanguage": current_snippet.get("defaultLanguage"),
        "defaultAudioLanguage": current_snippet.get("defaultAudioLanguage"),
        "privacyStatus": current_status.get("privacyStatus"),
    }
    for key in expected:
        if key == "tags":
            if not tags_equal(expected[key], actual[key]):
                problems.append(f"{key}: expected={expected[key]!r} actual={actual[key]!r}")
        elif expected[key] != actual[key]:
            problems.append(f"{key}: expected={expected[key]!r} actual={actual[key]!r}")
    return problems


def compare_metadata(current: dict[str, Any], proposal: dict[str, Any]) -> list[str]:
    snippet = current.get("snippet", {})
    problems: list[str] = []
    checks = {
        "title": (snippet.get("title"), proposal["proposed_title"]),
        "description": (snippet.get("description"), proposal["proposed_description"]),
        "tags": (normalized_tags(snippet.get("tags")), normalized_tags(proposal["proposed_tags"])),
    }
    for key, (actual, expected) in checks.items():
        if key == "tags":
            if not tags_equal(actual, expected):
                problems.append(f"{key}: expected={expected!r} actual={actual!r}")
        elif actual != expected:
            problems.append(f"{key}: expected={expected!r} actual={actual!r}")
    return problems


async def main() -> None:
    package = load_json(PACKAGE_PATH)
    if package.get("status") != "READY_FOR_REVIEW":
        raise RuntimeError("package is not READY_FOR_REVIEW")
    videos = package.get("videos")
    if not isinstance(videos, list) or len(videos) != 8:
        raise RuntimeError("package must contain exactly eight videos")

    for proposal in videos:
        if len(str(proposal["proposed_title"])) > 100:
            raise RuntimeError(f"title exceeds 100 characters: {proposal['video_id']}")
        tag_chars = len(",".join(normalized_tags(proposal["proposed_tags"])))
        if tag_chars > 500:
            raise RuntimeError(f"tags exceed 500 characters: {proposal['video_id']}")
        thumbnail = ROOT / str(proposal["thumbnail"])
        if not thumbnail.is_file():
            raise FileNotFoundError(thumbnail)
        if thumbnail.stat().st_size > 2 * 1024 * 1024:
            raise RuntimeError(f"thumbnail exceeds 2 MiB: {thumbnail}")

    credentials = await YouTubeOAuthClient(
        get_secret_provider()
    ).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            f"authenticated channel mismatch: {channel.youtube_channel_id}"
        )

    # Preflight every target before any write.
    preflight: dict[str, dict[str, Any]] = {}
    for proposal in videos:
        video_id = str(proposal["video_id"])
        current = await get_item(client, video_id)
        snapshot_path = Path("storage/changesets") / f"{video_id}_snapshot.json"
        snapshot = load_json(snapshot_path)
        problems = compare_snapshot(current, snapshot, video_id)
        already_applied = not compare_metadata(current, proposal)
        if problems and not already_applied:
            raise RuntimeError(
                f"preflight mismatch for {video_id}; no SEO writes performed: "
                + " | ".join(problems)
            )
        preflight[video_id] = {
            "title": current.get("snippet", {}).get("title"),
            "description": current.get("snippet", {}).get("description"),
            "tags": normalized_tags(current.get("snippet", {}).get("tags")),
            "privacyStatus": current.get("status", {}).get("privacyStatus"),
            "publishAt": current.get("status", {}).get("publishAt"),
            "duration": current.get("contentDetails", {}).get("duration"),
            "already_applied": already_applied,
        }
    print(json.dumps({"event": "preflight_passed", "videos": list(preflight)}), flush=True)

    result: dict[str, Any] = {
        "status": "APPLYING",
        "started_at": datetime.now(UTC).isoformat(),
        "channel_id": EXPECTED_CHANNEL_ID,
        "preflight": preflight,
        "videos": {},
    }
    save_json(STATE_PATH, result)

    for proposal in videos:
        video_id = str(proposal["video_id"])
        current = await get_item(client, video_id)
        if not compare_metadata(current, proposal):
            result["videos"][video_id] = {
                "metadata": "already_verified",
                "title": current.get("snippet", {}).get("title"),
                "description": current.get("snippet", {}).get("description"),
                "tags": normalized_tags(current.get("snippet", {}).get("tags")),
                "privacyStatus": current.get("status", {}).get("privacyStatus"),
                "publishAt": current.get("status", {}).get("publishAt"),
            }
            save_json(STATE_PATH, result)
            print(json.dumps({"event": "metadata_already_verified", "video_id": video_id}), flush=True)
            continue
        snippet = current.get("snippet", {})
        body = {
            "id": video_id,
            "snippet": {
                "title": str(proposal["proposed_title"]),
                "description": str(proposal["proposed_description"]),
                "tags": normalized_tags(proposal["proposed_tags"]),
                "categoryId": str(snippet.get("categoryId") or "20"),
            },
        }
        if snippet.get("defaultLanguage"):
            body["snippet"]["defaultLanguage"] = snippet["defaultLanguage"]
        if snippet.get("defaultAudioLanguage"):
            body["snippet"]["defaultAudioLanguage"] = snippet["defaultAudioLanguage"]
        await asyncio.to_thread(
            client.service.videos().update(part="snippet", body=body).execute
        )
        await asyncio.sleep(5)
        verified = await get_item(client, video_id)
        metadata_problems = compare_metadata(verified, proposal)
        if metadata_problems:
            raise RuntimeError(
                f"metadata readback mismatch for {video_id}: "
                + " | ".join(metadata_problems)
            )
        verified_status = verified.get("status", {})
        before_status = preflight[video_id]
        if (
            verified_status.get("privacyStatus") != before_status["privacyStatus"]
            or verified_status.get("publishAt") != before_status["publishAt"]
        ):
            raise RuntimeError(
                f"status changed unexpectedly for {video_id}: "
                f"before={before_status} after={verified_status}"
            )
        result["videos"][video_id] = {
            "metadata": "verified",
            "title": verified.get("snippet", {}).get("title"),
            "description": verified.get("snippet", {}).get("description"),
            "tags": normalized_tags(verified.get("snippet", {}).get("tags")),
            "privacyStatus": verified_status.get("privacyStatus"),
            "publishAt": verified_status.get("publishAt"),
        }
        save_json(STATE_PATH, result)
        print(json.dumps({"event": "metadata_verified", "video_id": video_id}), flush=True)

    for proposal in videos:
        video_id = str(proposal["video_id"])
        thumbnail_path = ROOT / str(proposal["thumbnail"])
        try:
            await client.set_thumbnail(video_id, str(thumbnail_path.resolve()))
        except Exception as exc:
            result["status"] = "PARTIAL_THUMBNAIL_FAILURE"
            result["thumbnail_error"] = {"video_id": video_id, "error": repr(exc)}
            save_json(STATE_PATH, result)
            raise
        verified = await get_item(client, video_id)
        thumbnails = verified.get("snippet", {}).get("thumbnails", {})
        if not thumbnails:
            raise RuntimeError(f"thumbnail readback has no thumbnails for {video_id}")
        result["videos"][video_id]["thumbnail"] = "verified"
        result["videos"][video_id]["thumbnail_kinds"] = sorted(thumbnails)
        save_json(STATE_PATH, result)
        print(
            json.dumps(
                {
                    "event": "thumbnail_verified",
                    "video_id": video_id,
                    "thumbnail_kinds": sorted(thumbnails),
                }
            ),
            flush=True,
        )

    result["status"] = "COMPLETE"
    result["completed_at"] = datetime.now(UTC).isoformat()
    save_json(STATE_PATH, result)
    print(json.dumps({"event": "complete", "state": str(STATE_PATH)}), flush=True)


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_arma_seo_approved.py", supported="Historical metadata update must be reissued as a reviewed package and applied through the Gateway.")

