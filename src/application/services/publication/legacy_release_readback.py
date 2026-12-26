"""Local reconciliation policy for the approved legacy release entrypoint.

The inputs are current readbacks obtained by the caller. These functions
validate shape and agreement; they cannot attest that any network call ran.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, NoReturn

from src.application.services.publication.publication_gateway import _readback_field_matches


class LegacyReadbackError(ValueError):
    """The release needs explicit reconciliation, not another blind write."""


def _block(reason: str) -> NoReturn:
    raise LegacyReadbackError(
        f"Legacy release reconciliation required: {reason}; no automatic promotion or downgrade"
    )


def require_approved_artifact_path(path: Path, approved_path: Path) -> None:
    """Refuse path aliases, symlinks or drift from the reviewed canonical path."""
    try:
        canonical = approved_path.resolve(strict=True)
        current = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise LegacyReadbackError("Approved artifact path is missing or invalid") from exc
    if (
        not approved_path.is_absolute()
        or canonical != approved_path
        or path.absolute() != approved_path
        or current != approved_path
        or not path.is_file()
    ):
        _block("approved artifact path changed or traverses a symlink")


def _read_approved_thumbnail(path: Path, approved_path: Path, expected_sha256: str) -> bytes:
    require_approved_artifact_path(path, approved_path)
    try:
        payload = path.read_bytes()
    except OSError as exc:
        raise LegacyReadbackError("Approved thumbnail could not be read") from exc
    require_approved_artifact_path(path, approved_path)
    if hashlib.sha256(payload).hexdigest() != expected_sha256:
        _block("approved thumbnail bytes changed")
    return payload


@contextmanager
def approved_thumbnail_snapshot(
    path: Path, approved_path: Path, expected_sha256: str
) -> Iterator[Path]:
    """Give the read-only CDN verifier the exact SHA-bound thumbnail bytes.

    A temporary private directory prevents drift from the original artifact
    while the network read is in progress. Revalidate both files on exit.
    This snapshot is never used for a thumbnail write.
    """
    payload = _read_approved_thumbnail(path, approved_path, expected_sha256)
    with TemporaryDirectory(prefix="yas-approved-thumbnail-") as directory:
        snapshot = Path(directory).resolve() / ("thumbnail" + approved_path.suffix)
        snapshot.write_bytes(payload)
        try:
            _read_approved_thumbnail(snapshot, snapshot, expected_sha256)
            yield snapshot
        finally:
            _read_approved_thumbnail(snapshot, snapshot, expected_sha256)
            _read_approved_thumbnail(path, approved_path, expected_sha256)


def canonical_release_visibility(
    privacy: object, publish_at: object
) -> tuple[Literal["private", "unlisted", "public"], str | None]:
    """Bind visibility and the exact scheduled instant, including no schedule."""
    normalized: Literal["private", "unlisted", "public"]
    if isinstance(privacy, str) and privacy.lower() == "private":
        normalized = "private"
    elif isinstance(privacy, str) and privacy.lower() == "unlisted":
        normalized = "unlisted"
    elif isinstance(privacy, str) and privacy.lower() == "public":
        normalized = "public"
    else:
        raise LegacyReadbackError("Release manifest has no valid final privacy")
    if publish_at is None:
        return normalized, None
    if not isinstance(publish_at, str):
        raise LegacyReadbackError("Reviewed publish_at must be a timezone-aware timestamp")
    try:
        schedule = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if schedule.utcoffset() is None:
            raise ValueError("missing timezone")
        return normalized, schedule.astimezone(UTC).isoformat()
    except (ValueError, OverflowError) as exc:
        raise LegacyReadbackError("Reviewed publish_at must be a timezone-aware timestamp") from exc


def require_bound_release_visibility(
    approved: Mapping[str, object], release: object
) -> tuple[Literal["private", "unlisted", "public"], str | None]:
    """Require explicit agreement between review manifest and OwnerOrder package."""
    if (
        "final_privacy" not in approved
        or "publish_at" not in approved
        or not isinstance(release, dict)
        or "privacy_status" not in release
        or "publish_at" not in release
    ):
        raise LegacyReadbackError("Visibility approval fields missing; prepare and review again")
    expected = canonical_release_visibility(approved["final_privacy"], approved["publish_at"])
    actual = canonical_release_visibility(release["privacy_status"], release["publish_at"])
    if actual != expected:
        raise LegacyReadbackError("Release privacy or schedule differs from reviewed approval")
    return expected


def require_legacy_owner_scope(
    operations: object, *, privacy: str, publish_at: str | None, playlist_id: object
) -> None:
    """Check every authorized mutation before the first remote write."""
    if privacy not in {"private", "unlisted", "public"}:
        raise LegacyReadbackError("Release manifest has no valid final privacy")
    required = {"publish", "metadata", "thumbnail"}
    if publish_at:
        required.add("schedule")
    elif privacy != "private":
        required.add("set_privacy")
    if playlist_id:
        required.add("add_to_playlist")
    if not isinstance(operations, (list, tuple, set, frozenset)) or not all(
        isinstance(operation, str) for operation in operations
    ):
        raise LegacyReadbackError("OwnerOrder operations are invalid")
    missing = required - set(operations)
    if missing:
        raise LegacyReadbackError(
            "OwnerOrder does not authorize every required publication intent: "
            + ", ".join(sorted(missing))
        )


def known_resume_video_id(
    *,
    remembered_video_id: object,
    remembered_order_id: object,
    order_id: str,
    attempt: object,
    channel_id: str,
    source_hash: str,
) -> str | None:
    """Resolve a known local upload identity without authorizing a second insert."""
    if remembered_video_id is not None and (
        not isinstance(remembered_video_id, str) or remembered_order_id != order_id
    ):
        _block("remembered upload does not belong to this order")
    if attempt is None:
        if remembered_video_id is not None:
            _block("remembered upload has no matching durable attempt record")
        return None
    if not isinstance(attempt, dict):
        _block("durable upload attempt record is invalid")
    if attempt.get("channel_id") != channel_id or attempt.get("source_hashes") != [source_hash]:
        _block("durable upload attempt differs from reviewed channel or source hash")
    attempted_id = attempt.get("remote_video_id")
    if attempted_id is None:
        if remembered_video_id is not None:
            _block("remembered upload is missing from durable attempt")
        # The gateway owns reconciliation of an insert whose response was lost.
        return None
    if (
        not isinstance(attempted_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{11}", attempted_id)
        or attempt.get("state") != "uploaded"
    ):
        _block("durable upload identity is invalid")
    if remembered_video_id is not None and remembered_video_id != attempted_id:
        _block("remembered upload differs from durable attempt")
    return attempted_id


def _require_identity(remote: object, channel_id: str, source_hash: str) -> dict:
    if not isinstance(remote, dict):
        _block("current video readback is unavailable")
    if remote.get("channel_id") != channel_id:
        _block("current video belongs to a different or unknown channel")
    # Adapter source_sha256 is a local attestation, not a remote media hash.
    if remote.get("source_sha256") != source_hash:
        _block("source hash attestation differs from reviewed render")
    return remote


def require_private_staging_readback(remote: object, *, channel_id: str, source_hash: str) -> None:
    current = _require_identity(remote, channel_id, source_hash)
    schedule = current.get("scheduled_publish_at_utc")
    if current.get("privacy_status") != "private" or schedule is not None and schedule != "":
        _block("video is already visible, scheduled, or its staging visibility is uncertain")


def _same_schedule(actual: object, expected: str | None) -> bool:
    if expected is None:
        return actual is None or actual == ""
    if not isinstance(actual, str) or not isinstance(expected, str):
        return False
    try:
        current = datetime.fromisoformat(actual.replace("Z", "+00:00"))
        wanted = datetime.fromisoformat(expected.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return current.utcoffset() is not None and wanted.utcoffset() is not None and current == wanted


def require_current_release_readback(
    remote: object,
    *,
    channel_id: str,
    source_hash: str,
    metadata: Mapping[str, object],
    expected_privacy: str,
    expected_schedule: str | None,
    processing_status: object,
    thumbnail_matches: object,
    playlist_matches: object,
) -> None:
    """Require *current* media/metadata/visibility readbacks, not cached receipts."""
    current = _require_identity(remote, channel_id, source_hash)
    if processing_status != "succeeded":
        _block("current processing is failed, pending, or unconfirmed")
    remote_metadata = current.get("metadata")
    if not isinstance(remote_metadata, dict) or not all(
        _readback_field_matches(remote_metadata.get(field), value)
        for field, value in metadata.items()
    ):
        _block("current metadata differs from the reviewed metadata")
    if thumbnail_matches is not True:
        _block("current thumbnail content readback failed")
    if playlist_matches is not True:
        _block("current playlist membership readback failed")
    if current.get("privacy_status") != expected_privacy:
        _block("current privacy differs from the reviewed visibility")
    if not _same_schedule(current.get("scheduled_publish_at_utc"), expected_schedule):
        _block("current publishAt differs from the reviewed schedule")
