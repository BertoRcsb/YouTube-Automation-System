from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime


class InvalidOwnerOrderError(ValueError):
    """Raised when an OwnerOrder validation fails."""
    pass


# Valid operations that can be authorized
VALID_OPERATIONS = frozenset({
    "research",
    "metadata",
    "thumbnail",
    "schedule",
    "publish"
})

_OPERATION_ALIASES = frozenset(
    {"set_privacy", "add_to_playlist", "studio_extras", "channel_branding"}
)

# Valid selection policies
VALID_SELECTION_POLICIES = frozenset({
    "all_strong"
})

# Valid cost policies
VALID_COST_POLICIES = frozenset({
    "standard",
    "low_cost"
})

_YOUTUBE_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass(frozen=True)
class OwnerOrder:
    """
    Immutable value object representing an owner's authorization for a single operation.

    Invariants:
    - channel_id must not be empty
    - target must be a video_id, live_id, or the literal "next_live_once"
    - operations must be non-empty and contain only valid operation strings
    - selection_policy must be one of VALID_SELECTION_POLICIES
    - schedule_slots must be valid HH:MM format times
    - related_video_policy is "disabled" by default or "required" for Shorts
    - algorithm_versions must be a mapping of algorithm name to version string
    - issued_at must be timezone-aware UTC datetime

    Note: This object does not contain passwords, approval codes, or raw user conversation text.
    """

    channel_id: str
    target: str
    operations: frozenset[str]
    selection_policy: str
    schedule_slots: tuple[str, ...]
    cost_policy: str
    algorithm_versions: Mapping[str, str]
    issued_at: datetime
    related_video_policy: str = "disabled"
    related_video_id: str | None = None
    include_vod: bool = False
    playlist_id: str | None = None

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        self._validate()

    def _validate(self) -> None:
        """Perform all validations. Raises InvalidOwnerOrderError on failure."""
        # Validate channel_id
        if not self.channel_id or not isinstance(self.channel_id, str):
            raise InvalidOwnerOrderError("channel_id must be a non-empty string")

        # Validate target
        if not self.target or not isinstance(self.target, str):
            raise InvalidOwnerOrderError("target must be a non-empty string")

        # Validate operations
        if not self.operations:
            raise InvalidOwnerOrderError("operations must not be empty")

        invalid_ops = self.operations - VALID_OPERATIONS - _OPERATION_ALIASES
        if invalid_ops:
            raise InvalidOwnerOrderError(
                f"Invalid operations: {invalid_ops}. Valid operations are: {VALID_OPERATIONS}"
            )

        # Validate selection_policy
        if self.selection_policy not in VALID_SELECTION_POLICIES:
            raise InvalidOwnerOrderError(
                f"selection_policy '{self.selection_policy}' not in {VALID_SELECTION_POLICIES}"
            )

        # Validate schedule_slots
        for slot in self.schedule_slots:
            if not self._is_valid_time_slot(slot):
                raise InvalidOwnerOrderError(
                    f"Invalid time slot '{slot}'. Must be HH:MM format (00:00-23:59)"
                )

        if self.related_video_policy not in {"disabled", "required"}:
            raise InvalidOwnerOrderError(
                "related_video_policy must always be 'disabled' or 'required'"
            )
        if self.related_video_policy == "required":
            if not self.related_video_id or not _YOUTUBE_VIDEO_ID.fullmatch(self.related_video_id):
                raise InvalidOwnerOrderError(
                    "related_video_id must be a valid YouTube video ID when required"
                )
        elif self.related_video_id is not None:
            raise InvalidOwnerOrderError(
                "related_video_id is only allowed when related_video_policy is 'required'"
            )
        if self.playlist_id is not None and (
            not isinstance(self.playlist_id, str) or not self.playlist_id.strip()
        ):
            raise InvalidOwnerOrderError("playlist_id must be a non-empty string or None")

        # Validate cost_policy
        if self.cost_policy not in VALID_COST_POLICIES:
            raise InvalidOwnerOrderError(
                f"cost_policy '{self.cost_policy}' not in {VALID_COST_POLICIES}"
            )

        # Validate algorithm_versions
        if not isinstance(self.algorithm_versions, Mapping):
            raise InvalidOwnerOrderError("algorithm_versions must be a Mapping")

        # Validate issued_at
        if not isinstance(self.issued_at, datetime):
            raise InvalidOwnerOrderError("issued_at must be a datetime object")

        if self.issued_at.tzinfo is None:
            raise InvalidOwnerOrderError("issued_at must be timezone-aware")

        # Check if it's UTC (we can't strictly enforce UTC timezone, but we document it)
        if self.issued_at.tzinfo.utcoffset(self.issued_at).total_seconds() != 0:
            raise InvalidOwnerOrderError("issued_at must be in UTC timezone")

    @staticmethod
    def _is_valid_time_slot(slot: str) -> bool:
        """Check if a time slot is in valid HH:MM format."""
        if not isinstance(slot, str):
            return False

        parts = slot.split(":")
        if len(parts) != 2:
            return False

        try:
            hour = int(parts[0])
            minute = int(parts[1])
            return 0 <= hour <= 23 and 0 <= minute <= 59
        except ValueError:
            return False

    def is_next_live_once(self) -> bool:
        """
        Check if this order targets the next live stream (one-time consumption).

        Returns True if target is the literal string "next_live_once".
        """
        return self.target == "next_live_once"


def normalize_and_hash(order: OwnerOrder) -> tuple[OwnerOrder, str]:
    """
    Produce a normalized representation of an OwnerOrder and compute its SHA256 hash.

    This function creates a deterministic JSON representation (with sorted keys) that
    can be used for persistence, comparison, and integrity checking. The original
    user conversation text is never persisted; only this normalized form and its hash.

    Args:
        order: The OwnerOrder to normalize and hash.

    Returns:
        A tuple of (order, hash_hex) where hash_hex is the hexadecimal SHA256 hash
        of the normalized representation.
    """
    import hashlib

    # Create a normalized dictionary representation
    normalized_dict = {
        "channel_id": order.channel_id,
        "target": order.target,
        "operations": sorted(order.operations),  # Sort for determinism
        "selection_policy": order.selection_policy,
        "schedule_slots": order.schedule_slots,  # Already a tuple
        "cost_policy": order.cost_policy,
        "algorithm_versions": dict(sorted(order.algorithm_versions.items())),
        "issued_at": order.issued_at.isoformat(),
        "related_video_policy": order.related_video_policy,
        "related_video_id": order.related_video_id,
        "include_vod": order.include_vod,
        "playlist_id": order.playlist_id,
    }

    # Create deterministic JSON (sorted keys, no extra whitespace)
    normalized_json = json.dumps(normalized_dict, sort_keys=True, separators=(",", ":"))

    # Compute SHA256 hash
    hash_obj = hashlib.sha256(normalized_json.encode("utf-8"))
    hash_hex = hash_obj.hexdigest()

    return order, hash_hex
