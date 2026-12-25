#!/usr/bin/env python3
"""Upload one approved live-Short package privately or unlisted.

This is deliberately a private-upload bridge.  It never publishes or schedules:
the creator must first add the mandatory Related video in YouTube Studio, then a
separate, explicitly approved release step may change privacy.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import _has_write_scope, get_secret_provider


EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path, label: str) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must contain a JSON object: {path}")
    return value


def _write_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _approved_candidate(
    report: dict[str, Any], candidate_id: str | None = None
) -> dict[str, Any]:
    if report.get("status") != "READY_FOR_REVIEW":
        raise ValueError("report is not READY_FOR_REVIEW")
    candidates = report.get("approved_candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("ready report has no approved candidates")
    if candidate_id is None:
        if len(candidates) != 1:
            raise ValueError(
                "multi-candidate report requires --candidate-id for a private upload"
            )
        candidate = candidates[0]
    else:
        candidate = next(
            (
                item
                for item in candidates
                if isinstance(item, dict)
                and str(item.get("candidate_id") or "") == candidate_id
            ),
            None,
        )
        if candidate is None:
            raise ValueError(f"approved candidate not found: {candidate_id}")
    if not isinstance(candidate, dict):
        raise ValueError("approved candidate is invalid")
    return candidate


def _verify_local(
    report_path: Path,
    approval_path: Path,
    candidate_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path, str]:
    report = _load_object(report_path, "ready report")
    approval = _load_object(approval_path, "publication approval")
    payload_sha = str(report.get("payload_sha256") or "")
    if not payload_sha or approval.get("payload_sha256") != payload_sha:
        raise ValueError("approval does not match the immutable READY_FOR_REVIEW payload")
    if approval.get("approved") is not True:
        raise ValueError("publication approval is not affirmative")

    candidate = _approved_candidate(report, candidate_id)
    metadata = candidate.get("metadata")
    qc = candidate.get("render_qc")
    if not isinstance(metadata, dict) or not isinstance(qc, dict):
        raise ValueError("candidate metadata/render QC is incomplete")
    if qc.get("passed") is not True or qc.get("upscaled") is not False:
        raise ValueError("render QC did not pass or reports an upscale")
    width = qc.get("width")
    height = qc.get("height")
    valid_dimensions = (width == 1080 and height == 1920) or (width == 720 and height == 1280)
    if not valid_dimensions:
        raise ValueError(
            f"render dimensions {width}x{height} are not approved (must be 1080x1920 or 720x1280)"
        )
    fps = float(qc.get("fps") or 0)
    if fps <= 0 or fps > 60.0 or qc.get("has_audio") is not True:
        raise ValueError("render must have fps between 0 and 60, and preserve native audio")

    media_path = Path(str(qc.get("output_path") or "")).resolve()
    if not media_path.is_file():
        raise FileNotFoundError(f"approved render is missing: {media_path}")
    render_sha = _sha256(media_path)
    if render_sha != qc.get("render_sha256") or render_sha != qc.get(
        "verified_render_sha256"
    ):
        raise ValueError("approved render bytes changed")
    return report, candidate, media_path, render_sha


def _processing_resource(client: YouTubeClient, video_id: str) -> dict[str, Any]:
    response = client.service.videos().list(
        part="status,processingDetails,contentDetails",
        id=video_id,
    ).execute()
    items = response.get("items", [])
    if not items:
        raise RuntimeError(f"uploaded video disappeared: {video_id}")
    item = items[0]
    return {
        "privacy_status": item.get("status", {}).get("privacyStatus"),
        "upload_status": item.get("status", {}).get("uploadStatus"),
        "processing_status": item.get("processingDetails", {}).get(
            "processingStatus"
        ),
        "definition": item.get("contentDetails", {}).get("definition"),
    }


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    report_path = Path(args.report).resolve()
    approval_path = Path(args.approval).resolve()
    report, candidate, media_path, render_sha = _verify_local(
        report_path, approval_path, args.candidate_id
    )
    metadata = candidate["metadata"]
    qc = candidate["render_qc"]
    candidate_id = str(candidate["candidate_id"])
    privacy_status = args.privacy_status
    state_path = report_path.with_name(f"private_upload_state.{candidate_id}.json")
    state = _load_object(state_path, "private upload state") if state_path.exists() else {}
    if state and (
        state.get("payload_sha256") != report["payload_sha256"]
        or state.get("render_sha256") != render_sha
    ):
        raise ValueError("existing upload state belongs to different approved bytes")
    if state and state.get("privacy_status") not in {None, privacy_status}:
        raise ValueError("existing upload state has a different privacy status")

    # Legacy approvals predate the trusted editorial/geometry review. Never
    # upload new Short bytes through this bridge until that workflow exists.
    if not state.get("video_id"):
        raise ValueError("REVIEW_REQUIRED: novo upload de Short aguarda revisão editorial confiável.")

    oauth = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth.get_authenticated_service()
    if not _has_write_scope(credentials):
        raise RuntimeError("YouTube OAuth token lacks write scope")
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            f"authenticated channel mismatch: {channel.youtube_channel_id}"
        )

    video_id = str(state.get("video_id") or "")
    if not video_id:
        video_id = await client.upload_video(
            file_path=str(media_path),
            title=str(metadata["title"]),
            description=str(metadata["description"]),
            tags=[str(tag) for tag in metadata["tags"]],
            category_id="20",
            privacy_status=privacy_status,
            default_language="pt-BR",
            default_audio_language="pt-BR",
        )
        state = {
            "schema_version": 1,
            "payload_sha256": report["payload_sha256"],
            "render_sha256": render_sha,
            "video_id": video_id,
            "uploaded_at": datetime.now(UTC).isoformat(),
            "privacy_status": privacy_status,
            "publication_authorized": False,
            "related_video_id": metadata["related_video_id"],
        }
        _write_atomic(state_path, state)
        print(f"UPLOAD_PRIVATE done: https://youtube.com/watch?v={video_id}", flush=True)
    else:
        print(f"UPLOAD_PRIVATE reused: https://youtube.com/watch?v={video_id}", flush=True)

    deadline = time.monotonic() + args.wait_seconds
    processing: dict[str, Any] = {}
    while time.monotonic() <= deadline:
        processing = _processing_resource(client, video_id)
        state["last_processing_check_at"] = datetime.now(UTC).isoformat()
        state["processing"] = processing
        _write_atomic(state_path, state)
        print(
            "PROCESSING "
            f"status={processing.get('processing_status')} "
            f"definition={processing.get('definition')} "
            f"privacy={processing.get('privacy_status')}",
            flush=True,
        )
        if processing.get("privacy_status") != privacy_status:
            raise RuntimeError(f"safety gate failed: expected privacy={privacy_status}")
        if processing.get("privacy_status") == "public":
            raise RuntimeError("safety gate failed: public upload is forbidden")
        if processing.get("processing_status") == "failed":
            raise RuntimeError("YouTube processing failed")
        if (
            processing.get("processing_status") == "succeeded"
            and processing.get("definition") == "hd"
        ):
            break
        await asyncio.sleep(args.poll_seconds)
    else:
        raise TimeoutError("YouTube did not confirm successful HD processing in time")

    details = await client.get_video_details(video_id)
    problems: list[str] = []
    if details.get("title") != metadata["title"]:
        problems.append("title mismatch")
    if details.get("description") != metadata["description"]:
        problems.append("description mismatch")
    remote_tags = {str(tag).strip().casefold() for tag in (details.get("tags") or [])}
    expected_tags = {str(tag).strip().casefold() for tag in metadata["tags"]}
    if remote_tags != expected_tags:
        problems.append("tags mismatch")
    if details.get("default_language") != "pt-BR":
        problems.append("defaultLanguage mismatch")
    if details.get("default_audio_language") != "pt-BR":
        problems.append("defaultAudioLanguage mismatch")
    expected_duration = float(qc.get("duration_seconds") or 0)
    if abs(float(details.get("duration_seconds") or 0) - expected_duration) > 1.0:
        problems.append("duration mismatch")
    if problems:
        raise RuntimeError("remote verification failed: " + "; ".join(problems))

    state.update(
        {
            "status": "UPLOADED_PRIVATE_READY_TO_SCHEDULE_WITHOUT_RELATED_VIDEO",
            "related_video_state": "READY_FOR_RELATED_VIDEO",
            "related_video_set_in_studio": False,
            "verified_at": datetime.now(UTC).isoformat(),
            "remote_details": details,
            "processing": processing,
            "privacy_status": privacy_status,
            "publication_authorized": False,
            "next_action": (
                "Set Related video to "
                f"{metadata['related_video_id']} in YouTube Studio before release"
            ),
        }
    )
    _write_atomic(state_path, state)
    return {"state_path": str(state_path), **state}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("report")
    parser.add_argument("--approval", required=True)
    parser.add_argument("--candidate-id")
    parser.add_argument("--privacy-status", choices=("private", "unlisted"), default="private")
    parser.add_argument("--wait-seconds", type=int, default=1800)
    parser.add_argument("--poll-seconds", type=int, default=15)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(_run(args)), ensure_ascii=False, indent=2))


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("upload_approved_live_short.py", supported="Use the canonical live-session order/publish flow with the persisted READY_FOR_REVIEW package.")

