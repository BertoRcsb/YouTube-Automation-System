"""Spec 033: pure editorial-week planning. No media, IO, or publication.

Input attestations must be independently verified against the actual source hash
before calling this helper. This helper cannot prove ownership, native quality or
editorial review itself, and its manifest is not a publication authorization.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any, TypedDict, TypeGuard

from src.application.services.daily_session_store import SAO_PAULO, SESSION_ID, VIDEO_ID

_FINAL = {"LIVE_FINISHED", "POST_PROCESSING", "PUBLISHED", "CLEANED"}


def _aware(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(SAO_PAULO) if parsed.tzinfo is not None else None


def _finite_number(value: Any) -> TypeGuard[int | float]:
    if type(value) not in (float, int):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class _Segment(TypedDict):
    start: float
    end: float
    reason: str


def _hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _source(state: dict, evidence: dict) -> dict | None:
    source = state.get("source") or {}
    digest = source.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        return None
    if (
        evidence.get("source_sha256") != digest
        or evidence.get("session_id") != state["session_id"]
        or evidence.get("live_id") != state["live_id"]
        or evidence.get("channel_id") != state["channel_id"]
        or any(
            evidence.get(k) is not True
            for k in (
                "owner_verified",
                "native_verified",
                "decode_verified",
                "audio_verified",
                "editorial_reviewed",
            )
        )
    ):
        return None
    width, height, duration = (evidence.get(k) for k in ("width", "height", "duration_seconds"))
    if (
        not _finite_number(width)
        or not _finite_number(height)
        or not _finite_number(duration)
        or width < 1920
        or height < 1080
        or duration <= 0
        or width <= height
    ):
        return None
    raw = evidence.get("segments")
    if not isinstance(raw, list) or not raw:
        return None
    segments: list[_Segment] = []
    for row in raw:
        if not isinstance(row, dict):
            return None
        start, end, reason = row.get("start"), row.get("end"), row.get("reason")
        if (
            not _finite_number(start)
            or not _finite_number(end)
            or not 0 <= start < end <= duration
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            return None
        segments.append({"start": start, "end": end, "reason": reason.strip()})
    segments.sort(key=lambda r: (r["start"], r["end"], r["reason"]))
    if any(a["end"] > b["start"] for a, b in zip(segments, segments[1:], strict=False)):
        return None
    return {
        "session_id": state["session_id"],
        "live_id": state["live_id"],
        "source_sha256": digest,
        "segments": segments,
        "reviewed_seconds": sum(r["end"] - r["start"] for r in segments),
        **(
            {"review_receipt_sha256": evidence["receipt_sha256"]}
            if "receipt_sha256" in evidence
            else {}
        ),
    }


def plan_weekly_compilation(
    states: Sequence[dict],
    evidences: Sequence[dict],
    *,
    channel_id: str,
    week_start: date,
    now: datetime,
    minimum_reviewed_seconds: float,
    mode: str = "single",
    existing_manifests: Sequence[dict] = (),
) -> dict:
    """Plan a CLOSED Sunday-Saturday BRT week, with no automatic rendering.

    A split is eligible only if BOTH halves meet the caller's editorial minimum.
    Otherwise it falls back to one weekly plan (or no plan). An explicit minimum
    is a quality decision, not a target to fill. Reservation conflicts fail closed;
    the caller must atomically reserve the whole weekly mode before rendering.
    """
    if not channel_id or week_start.weekday() != 6 or now.tzinfo is None:
        raise ValueError("Explicit channel, Sunday week_start and aware now required")
    if (
        mode not in {"single", "split"}
        or not _finite_number(minimum_reviewed_seconds)
        or minimum_reviewed_seconds <= 0
    ):
        raise ValueError("Invalid mode or minimum reviewed seconds")
    week_end = week_start + timedelta(days=7)
    base = {
        "channel_id": channel_id,
        "week_start": week_start.isoformat(),
        "week_end_exclusive": week_end.isoformat(),
        "requested_mode": mode,
    }
    if now.astimezone(SAO_PAULO).date() < week_end:
        return {**base, "status": "WAITING_WEEK_CLOSE", "plans": [], "excluded": []}
    eligible = []
    excluded = []
    counts: dict[str, int] = {}
    for state in states:
        if (
            state.get("channel_id") == channel_id
            and isinstance(state.get("live_id"), str)
            and not str(state.get("session_id", "")).startswith("compilacao-")
            and not state.get("compilation")
        ):
            counts[state["live_id"]] = counts.get(state["live_id"], 0) + 1
    for state in states:
        sid, lid = state.get("session_id"), state.get("live_id")
        if str(sid).startswith("compilacao-") or state.get("compilation"):
            continue
        ended = _aware(state.get("ended_at"))
        if ended is None or not week_start <= ended.date() < week_end:
            continue
        reason = None
        if state.get("channel_id") != channel_id:
            reason = "wrong_channel"
        elif (
            not isinstance(sid, str)
            or not SESSION_ID.fullmatch(sid)
            or sid.startswith("compilacao-")
            or not isinstance(lid, str)
            or not VIDEO_ID.fullmatch(lid)
            or state.get("phase") not in _FINAL
            or state.get("status") not in _FINAL
        ):
            reason = "not_final_own_live"
        elif counts[lid] != 1 or sum(s.get("session_id") == sid for s in states) != 1:
            reason = "duplicate_identity"
        else:
            matches = [e for e in evidences if e.get("session_id") == sid]
            verified = _source(state, matches[0]) if len(matches) == 1 else None
            if verified is None:
                reason = "missing_or_invalid_verified_evidence"
            else:
                eligible.append((ended.isoformat(), verified))
        if reason:
            excluded.append({"session_id": sid, "reason": reason})
    eligible.sort(key=lambda x: (x[0], x[1]["live_id"]))
    # The same immutable content hash may not be reused across distinct lives.
    hashes = [v["source_sha256"] for _, v in eligible]
    unique = []
    for stamp, source in eligible:
        if hashes.count(source["source_sha256"]) != 1:
            excluded.append({"session_id": source["session_id"], "reason": "duplicate_media"})
        else:
            unique.append((stamp, source))
    excluded.sort(key=lambda row: (str(row["session_id"]), row["reason"]))

    def subset(start: date, end: date) -> list[dict]:
        return [v for stamp, v in unique if start <= datetime.fromisoformat(stamp).date() < end]

    def enough(rows: list[dict]) -> bool:
        return sum(r["reviewed_seconds"] for r in rows) >= minimum_reviewed_seconds

    split = week_start + timedelta(days=4)
    left, right = subset(week_start, split), subset(split, week_end)
    if mode == "split" and enough(left) and enough(right):
        windows = [("sun-wed", week_start, split, left), ("thu-sat", split, week_end, right)]
        effective = "split"
    elif enough(left + right):
        windows = [("full", week_start, week_end, left + right)]
        effective = "single"
    else:
        return {**base, "status": "INSUFFICIENT_EVIDENCE", "plans": [], "excluded": excluded}
    plans: list[dict[str, Any]] = []
    candidate: dict[str, str] = {}
    for label, start, end, rows in windows:
        key = f"{channel_id}:{week_start.isoformat()}:{label}"
        item: dict[str, Any] = {
            "channel_id": channel_id,
            "week_start": week_start.isoformat(),
            "mode": effective,
            "window": label,
            "start": start.isoformat(),
            "end_exclusive": end.isoformat(),
            "key": key,
            "sources": rows,
        }
        digest = _hash(item)
        candidate[key] = digest
        plans.append({**item, "manifest_sha256": digest})
    previous = [
        m
        for m in existing_manifests
        if m.get("channel_id") == channel_id and m.get("week_start") == week_start.isoformat()
    ]
    if previous and (
        len(previous) != len(plans)
        or any(not isinstance(m.get("key"), str) for m in previous)
        or {m.get("key") for m in previous} != set(candidate)
        or any(
            candidate.get(m["key"]) != m.get("manifest_sha256")
            or _hash({k: v for k, v in m.items() if k != "manifest_sha256"})
            != m.get("manifest_sha256")
            for m in previous
        )
    ):
        return {**base, "status": "RESERVATION_CONFLICT", "plans": [], "excluded": excluded}
    return {
        **base,
        "status": "PLAN_ONLY",
        "effective_mode": effective,
        "plans": plans,
        "excluded": excluded,
    }
