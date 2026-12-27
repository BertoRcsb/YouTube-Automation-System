"""Strict evidence for a completed YouTube broadcast, not a title prediction."""

from datetime import UTC, datetime


def _aware_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def completed_live_contradicted(row: dict, *, now: datetime | None = None) -> bool:
    """Explicit incompatible evidence blocks reuse of a historical record.

    Legacy missing details do not disprove an old live; present but malformed
    timestamps, a false claimed evidence basis, or incompatible broadcast status do.
    """
    marker = row.get("live_broadcast_content")
    if marker is not None and (
        not isinstance(marker, str) or marker.casefold() not in {"", "none", "completed"}
    ):
        return True
    evidence = row.get("format_evidence")
    claimed = (
        isinstance(evidence, dict) and evidence.get("basis") == "YOUTUBE_LIVE_STREAMING_DETAILS"
    )
    details_present = (
        row.get("live_actual_start") is not None or row.get("live_actual_end") is not None
    )
    return (claimed or details_present) and completed_live_interval(row, now=now) is None


def completed_live_interval(
    row: dict, *, now: datetime | None = None
) -> tuple[datetime, datetime] | None:
    """Require actual start/end and reject contradictory broadcast statuses."""
    raw_marker = row.get("live_broadcast_content")
    if raw_marker is not None and not isinstance(raw_marker, str):
        return None
    marker = (raw_marker or "").casefold()
    if marker not in {"", "none", "completed"}:
        return None
    start = _aware_timestamp(row.get("live_actual_start"))
    end = _aware_timestamp(row.get("live_actual_end"))
    if start is None or end is None or not start < end <= (now or datetime.now(UTC)):
        return None
    return start, end
