"""Validation and scheduling for an immutable, single-approval Shorts batch."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.application.workflow.universal_contracts import ShortBatchManifest


class ShortBatchError(ValueError):
    pass


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_schedule(
    start_day: date, *, count: int = 30, timezone: str = "America/Sao_Paulo"
) -> list[str]:
    """Return three timezone-aware slots per day at 12:00, 17:00 and 19:30."""
    tz = ZoneInfo(timezone)
    slots = (time(12, 0), time(17, 0), time(19, 30))
    return [
        datetime.combine(
            start_day + timedelta(days=index // 3), slots[index % 3], tzinfo=tz
        ).isoformat()
        for index in range(count)
    ]


def load_and_validate_manifest(path: str | Path, *, require_count: int = 30) -> ShortBatchManifest:
    manifest_path = Path(path)
    manifest = ShortBatchManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if len(manifest.items) != require_count:
        raise ShortBatchError(f"batch requires {require_count} items; found {len(manifest.items)}")
    if len(manifest.reserves) < 10:
        raise ShortBatchError("batch requires at least 10 reserves")
    slots: set[str] = set()
    previous_source: str | None = None
    for item in manifest.items:
        media = Path(item.file_path)
        if not media.is_file() or sha256_file(media) != item.file_sha256:
            raise ShortBatchError(f"media hash mismatch: {item.short_id}")
        if item.score < 75:
            raise ShortBatchError(f"editorial score below 75: {item.short_id}")
        if item.source_end_ms <= item.source_start_ms:
            raise ShortBatchError(f"invalid source range: {item.short_id}")
        if item.publish_at in slots:
            raise ShortBatchError(f"duplicate publish slot: {item.publish_at}")
        slots.add(item.publish_at)
        if previous_source == item.source_video_id:
            raise ShortBatchError(f"adjacent items reuse source: {item.short_id}")
        previous_source = item.source_video_id
        thumbnail_hashes = set(item.thumbnail_hashes)
        if len(thumbnail_hashes) != 3 or len(set(item.thumbnail_paths)) != 3:
            raise ShortBatchError(f"three distinct thumbnails required: {item.short_id}")
        for thumb_path, expected_hash in zip(
            item.thumbnail_paths, item.thumbnail_hashes, strict=True
        ):
            thumb = Path(thumb_path)
            if not thumb.is_file() or sha256_file(thumb) != expected_hash:
                raise ShortBatchError(f"thumbnail hash mismatch: {item.short_id}")
            if thumb.stat().st_size >= 2 * 1024 * 1024:
                raise ShortBatchError(f"thumbnail exceeds 2 MB: {item.short_id}")
        if not item.claim_ledger:
            raise ShortBatchError(f"claim ledger missing: {item.short_id}")
    return manifest


def approval_digest(path: str | Path) -> str:
    return sha256_file(path)


def write_approval(path: str | Path, *, approved_by: str) -> Path:
    manifest_path = Path(path).resolve()
    manifest = load_and_validate_manifest(manifest_path)
    approval_path = manifest_path.with_suffix(".approval.json")
    payload = {
        "batch_id": manifest.batch_id,
        "manifest_path": str(manifest_path),
        "manifest_sha256": approval_digest(manifest_path),
        "approved_by": approved_by,
        "approved_at": datetime.now(ZoneInfo(manifest.timezone)).isoformat(),
    }
    approval_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return approval_path


def verify_approval(path: str | Path) -> dict:
    manifest_path = Path(path).resolve()
    approval_path = manifest_path.with_suffix(".approval.json")
    if not approval_path.is_file():
        raise ShortBatchError("batch has no human approval")
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    if not isinstance(approval, dict):
        raise ShortBatchError("batch approval must contain a JSON object")
    if approval.get("manifest_sha256") != approval_digest(manifest_path):
        raise ShortBatchError("approved manifest changed; create a new review")
    return approval
