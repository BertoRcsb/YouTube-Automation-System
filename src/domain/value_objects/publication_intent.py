"""
PublicationIntent and PublicationReceipt value objects for YouTube publication gateway.

Core principle: Intent contains all input needed for a publication operation (upload, metadata,
thumbnail, schedule). Receipt contains remote confirmation (video ID, hashes sent, status).
Never includes prompts, raw logs, or detailed error messages in either object.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

# YouTube video ID format: 11 alphanumeric characters (uppercase, lowercase, underscore, hyphen)
_YOUTUBE_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
# A channel ID has its own shape; the receipt of a channel write says so via target_kind.
_REMOTE_CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_CHANNEL_BRANDING_FIELDS = frozenset({"keywords", "description", "default_language"})


class InvalidPublicationIntentError(ValueError):
    """Raised when a PublicationIntent validation fails."""

    pass


class InvalidPublicationReceiptError(ValueError):
    """Raised when a PublicationReceipt validation fails."""

    pass


@dataclass(frozen=True)
class PublicationIntent:
    """
    Immutable value object representing intent to perform a publication operation.

    Invariants:
    - owner_order_hash: non-empty string (SHA256 hex of normalized OwnerOrder)
    - channel_id: non-empty string (YouTube channel ID)
    - source_id: non-empty string (live_id or video_id of origin)
    - candidate_id: non-empty string (identifier for this candidate within source)
    - operation: one of {"upload_private", "update_metadata", "set_thumbnail", "schedule_publish", "set_privacy", "add_to_playlist"}
    - source_hashes: non-empty tuple of SHA256 hex strings (content/media involved)
    - render_sha256: optional SHA256 hex of rendered thumbnail bytes
    - thumbnail_sha256: optional SHA256 hex of final thumbnail
    - metadata_payload: optional mapping of metadata fields
    - scheduled_publish_at_utc: optional ISO-8601 UTC string, must have timezone if provided
    - privacy_status: one of {"private", "unlisted", "public"}, defaults to "private"
    - related_video_policy: "disabled" for standalone items or "required" for Shorts
    - related_video_id: valid channel video ID when a related video is required
    - created_at: timezone-aware datetime in UTC

    Note: This object does not contain raw prompts, LLM responses, or intermediate logs.
    Only deterministic inputs and results are captured.
    """

    owner_order_hash: str
    channel_id: str
    source_id: str
    candidate_id: str
    operation: Literal[
        "upload_private",
        "update_metadata",
        "set_thumbnail",
        "schedule_publish",
        "set_privacy",
        "add_to_playlist",
        "update_channel_branding",
    ]
    source_hashes: tuple[str, ...]
    render_sha256: str | None = None
    thumbnail_sha256: str | None = None
    metadata_payload: Mapping[str, Any] = field(default_factory=dict)
    scheduled_publish_at_utc: str | None = None
    privacy_status: Literal["private", "unlisted", "public"] = "private"
    related_video_policy: Literal["disabled", "required"] = "disabled"
    related_video_id: str | None = None
    thumbnail_path: str | None = None
    playlist_id: str | None = None
    order_id: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        self._validate()

    def _validate(self) -> None:
        """Perform all validations. Raises InvalidPublicationIntentError on failure."""
        # Validate owner_order_hash
        if not self.owner_order_hash or not isinstance(self.owner_order_hash, str):
            raise InvalidPublicationIntentError("owner_order_hash must be a non-empty string")
        if self.order_id is not None and (
            not isinstance(self.order_id, str) or not self.order_id.strip()
        ):
            raise InvalidPublicationIntentError("order_id must be a non-empty string or None")

        # Validate channel_id
        if not self.channel_id or not isinstance(self.channel_id, str):
            raise InvalidPublicationIntentError("channel_id must be a non-empty string")

        # Validate source_id
        if not self.source_id or not isinstance(self.source_id, str):
            raise InvalidPublicationIntentError("source_id must be a non-empty string")

        # Validate candidate_id
        if not self.candidate_id or not isinstance(self.candidate_id, str):
            raise InvalidPublicationIntentError("candidate_id must be a non-empty string")

        # Validate operation (type checking is handled by Literal, but we validate the value)
        valid_operations = {
            "upload_private",
            "update_metadata",
            "set_thumbnail",
            "schedule_publish",
            "set_privacy",
            "add_to_playlist",
            "update_channel_branding",
        }
        if self.operation not in valid_operations:
            raise InvalidPublicationIntentError(
                f"operation must be one of {valid_operations}, got '{self.operation}'"
            )

        # Validate source_hashes
        if not self.source_hashes:
            raise InvalidPublicationIntentError("source_hashes must be a non-empty tuple")

        for hash_val in self.source_hashes:
            if not isinstance(hash_val, str) or not hash_val:
                raise InvalidPublicationIntentError("source_hashes must contain non-empty strings")

        # Validate render_sha256 if provided
        if (self.render_sha256 is not None) and (
            not isinstance(self.render_sha256, str) or not self.render_sha256
        ):
            raise InvalidPublicationIntentError("render_sha256 must be a non-empty string or None")

        # Validate thumbnail_sha256 if provided
        if (self.thumbnail_sha256 is not None) and (
            not isinstance(self.thumbnail_sha256, str) or not self.thumbnail_sha256
        ):
            raise InvalidPublicationIntentError(
                "thumbnail_sha256 must be a non-empty string or None"
            )

        # Validate metadata_payload
        if not isinstance(self.metadata_payload, Mapping):
            raise InvalidPublicationIntentError("metadata_payload must be a Mapping")

        # Validate scheduled_publish_at_utc if provided
        if self.scheduled_publish_at_utc is not None:
            if not isinstance(self.scheduled_publish_at_utc, str):
                raise InvalidPublicationIntentError(
                    "scheduled_publish_at_utc must be a string or None"
                )

            # Validate ISO-8601 format and timezone presence
            try:
                # Try to parse as ISO-8601
                parsed_dt = datetime.fromisoformat(self.scheduled_publish_at_utc)
                # Ensure it has timezone info
                if parsed_dt.tzinfo is None:
                    raise InvalidPublicationIntentError(
                        "scheduled_publish_at_utc must include timezone info (ISO-8601 with Z or +00:00)"
                    )
            except ValueError as e:
                raise InvalidPublicationIntentError(
                    f"scheduled_publish_at_utc must be valid ISO-8601 UTC format: {e}"
                ) from e

        # Validate privacy_status
        valid_privacy = {"private", "unlisted", "public"}
        if self.privacy_status not in valid_privacy:
            raise InvalidPublicationIntentError(
                f"privacy_status must be one of {valid_privacy}, got '{self.privacy_status}'"
            )

        if self.related_video_policy not in {"disabled", "required"}:
            raise InvalidPublicationIntentError(
                "related_video_policy must always be 'disabled' or 'required'"
            )

        if self.related_video_policy == "required":
            if not self.related_video_id or not _YOUTUBE_VIDEO_ID.fullmatch(self.related_video_id):
                raise InvalidPublicationIntentError(
                    "related_video_id must be a valid YouTube video ID when related video is required"
                )
        elif self.related_video_id is not None:
            raise InvalidPublicationIntentError(
                "related_video_id is only allowed when related_video_policy is 'required'"
            )

        if self.operation == "set_thumbnail":
            if not self.thumbnail_path:
                raise InvalidPublicationIntentError("set_thumbnail requires thumbnail_path")
            if not self.thumbnail_sha256:
                raise InvalidPublicationIntentError("set_thumbnail requires thumbnail_sha256")
        elif self.thumbnail_path is not None:
            raise InvalidPublicationIntentError("thumbnail_path is only valid for set_thumbnail")

        if self.operation == "add_to_playlist":
            if not self.playlist_id:
                raise InvalidPublicationIntentError("add_to_playlist requires playlist_id")
        elif self.playlist_id is not None:
            raise InvalidPublicationIntentError("playlist_id is only valid for add_to_playlist")

        if self.operation == "update_channel_branding":
            # The target is the channel itself, never a video ID.
            if self.candidate_id != self.channel_id or self.source_id != self.channel_id:
                raise InvalidPublicationIntentError(
                    "update_channel_branding targets the channel: source_id and candidate_id must equal channel_id"
                )
            if not _REMOTE_CHANNEL_ID.fullmatch(self.channel_id):
                raise InvalidPublicationIntentError(
                    f"update_channel_branding needs a channel id (UC + 22 characters), got '{self.channel_id}'"
                )
            payload = self.metadata_payload
            if set(payload) != _CHANNEL_BRANDING_FIELDS:
                raise InvalidPublicationIntentError(
                    f"update_channel_branding payload must have exactly {sorted(_CHANNEL_BRANDING_FIELDS)}"
                )
            keywords = payload["keywords"]
            if not isinstance(keywords, (list, tuple)) or not all(
                isinstance(k, str) for k in keywords
            ):
                raise InvalidPublicationIntentError("channel keywords must be a list of strings")
            for name in ("description", "default_language"):
                if not isinstance(payload[name], str) or not payload[name].strip():
                    raise InvalidPublicationIntentError(
                        f"channel {name} must be a non-empty string"
                    )

        # Validate created_at
        if not isinstance(self.created_at, datetime):
            raise InvalidPublicationIntentError("created_at must be a datetime object")

        if self.created_at.tzinfo is None:
            raise InvalidPublicationIntentError("created_at must be timezone-aware")


@dataclass(frozen=True)
class PublicationReceipt:
    """
    Immutable value object representing confirmation of a successful publication.

    Invariants:
    - idempotency_key: non-empty string (derived from intent, for deduplication)
    - remote_video_id: non-empty string matching YouTube video ID format (11 chars: [A-Za-z0-9_-])
    - applied_at_utc: timezone-aware datetime in UTC
    - sent_hashes: tuple of SHA256 hex strings (what was actually sent)
    - processing_status: one of {"pending", "succeeded", "failed"}
    - readback_matches: boolean (did GET after write confirm the sent data?)

    Note: Never includes raw LLM prompts, error messages, or intermediate logs.
    Only what's needed for idempotency and integrity checking.
    """

    idempotency_key: str
    remote_video_id: str
    applied_at_utc: datetime
    sent_hashes: tuple[str, ...] = field(default_factory=tuple)
    processing_status: Literal["pending", "succeeded", "failed"] = "pending"
    readback_matches: bool = False
    # "channel" only for update_channel_branding: remote_video_id then carries the
    # channel ID. Video IDs keep their strict 11-character validation.
    target_kind: Literal["video", "channel"] = "video"

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        self._validate()

    def _validate(self) -> None:
        """Perform all validations. Raises InvalidPublicationReceiptError on failure."""
        # Validate idempotency_key
        if not self.idempotency_key or not isinstance(self.idempotency_key, str):
            raise InvalidPublicationReceiptError("idempotency_key must be a non-empty string")

        # Validate remote_video_id
        if not self.remote_video_id or not isinstance(self.remote_video_id, str):
            raise InvalidPublicationReceiptError("remote_video_id must be a non-empty string")

        if self.target_kind not in {"video", "channel"}:
            raise InvalidPublicationReceiptError("target_kind must be 'video' or 'channel'")
        if self.target_kind == "channel":
            if not _REMOTE_CHANNEL_ID.fullmatch(self.remote_video_id):
                raise InvalidPublicationReceiptError(
                    f"remote channel id has an invalid shape: '{self.remote_video_id}'"
                )
        elif not _YOUTUBE_VIDEO_ID.match(self.remote_video_id):
            raise InvalidPublicationReceiptError(
                f"remote_video_id must be 11 alphanumeric characters ([A-Za-z0-9_-]), got '{self.remote_video_id}'"
            )

        # Validate applied_at_utc
        if not isinstance(self.applied_at_utc, datetime):
            raise InvalidPublicationReceiptError("applied_at_utc must be a datetime object")

        if self.applied_at_utc.tzinfo is None:
            raise InvalidPublicationReceiptError("applied_at_utc must be timezone-aware")

        # Validate sent_hashes
        for hash_val in self.sent_hashes:
            if not isinstance(hash_val, str) or not hash_val:
                raise InvalidPublicationReceiptError("sent_hashes must contain non-empty strings")

        # Validate processing_status
        valid_statuses = {"pending", "succeeded", "failed"}
        if self.processing_status not in valid_statuses:
            raise InvalidPublicationReceiptError(
                f"processing_status must be one of {valid_statuses}, got '{self.processing_status}'"
            )

        # Validate readback_matches
        if not isinstance(self.readback_matches, bool):
            raise InvalidPublicationReceiptError("readback_matches must be a boolean")


def require_verified_publication_result(
    *, operation: str, processing_status: object, readback_matches: object
) -> None:
    """Reject incomplete publication stages before permitting the next intent.

    This is a local policy decision on the status returned by the actual
    gateway; it does not itself attest to remote processing or readback.
    An upload is kept available for reconciliation, but only completed and
    verified processing may progress to metadata, thumbnail or visibility.
    """
    if operation == "Upload" and processing_status != "succeeded":
        if processing_status == "pending":
            raise InvalidPublicationReceiptError(
                "Upload processing pending or poll timed out; no further publication intents allowed"
            )
        raise InvalidPublicationReceiptError(
            "Upload processing failed or unconfirmed; no further publication intents allowed"
        )
    if readback_matches is not True:
        raise InvalidPublicationReceiptError(f"{operation} readback failed")
    if processing_status != "succeeded":
        raise InvalidPublicationReceiptError(f"{operation} processing not confirmed")


def idempotency_key(intent: PublicationIntent) -> str:
    """
    Generate a deterministic idempotency key from a PublicationIntent.

    The key is derived from the combination of:
    - channel_id
    - source_id
    - candidate_id
    - operation

    Concatenated with a fixed separator ("|"), then SHA256 hashed to hex.

    This key ensures that the SAME combination of (channel, source, candidate, operation)
    will ALWAYS produce the SAME key, regardless of changes to metadata_payload, render_sha256,
    created_at, or other volatile fields. This is critical for idempotency detection.

    Args:
        intent: The PublicationIntent to hash.

    Returns:
        Hexadecimal SHA256 hash string (64 characters).
    """
    # Concatenate the four key fields with a fixed separator
    key_components = [
        intent.order_id or "",
        intent.channel_id,
        intent.source_id,
        intent.candidate_id,
        intent.operation,
        intent.related_video_policy,
        intent.related_video_id or "",
        intent.privacy_status if intent.operation == "set_privacy" else "",
        intent.playlist_id or "",
    ]

    key_string = "|".join(key_components)

    # Compute SHA256 hex
    hash_obj = hashlib.sha256(key_string.encode("utf-8"))
    return hash_obj.hexdigest()
