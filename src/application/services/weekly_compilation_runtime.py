"""Local-only weekly source review, reservation and execution (spec 033).

A native origin and editorial review require an explicit owner confirmation.
No inferred native quality, downloads, or publication are performed here.
"""

from __future__ import annotations

import hashlib
import math
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from src.application.services.daily_ingestion import _signature
from src.application.services.daily_session_store import (
    SAO_PAULO,
    DailySessionError,
    file_lock,
    read_json,
    write_json,
)
from src.application.services.weekly_compilation_plan import (
    _aware,
    _hash,
    _source,
    plan_weekly_compilation,
)
from src.infrastructure.video.ffprobe import FFProbeWrapper

BERTO_CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
REVIEW_FILE = "weekly_source_review.json"
_FINAL = {"LIVE_FINISHED", "POST_PROCESSING", "PUBLISHED", "CLEANED"}


def _sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _owned_file(store, state, filename) -> Path:
    directory = store.directory(state["session_id"])
    path = Path(filename)
    if path.is_symlink():
        raise DailySessionError("Unsupported symbolic link in source.")
    path = path.resolve(strict=True)
    root = os.getenv("DAILY_RECORDINGS_ROOT")
    allowed = [directory.resolve()]
    if root:
        allowed.append(Path(root).expanduser().resolve())
    if not path.is_file() or not any(path.is_relative_to(r) for r in allowed):
        raise DailySessionError("Source outside authorized session or recordings root.")
    return path


def _actual_media(path: Path) -> dict:
    """Verify actual bytes and decode all video and audio, not sampled frames."""
    before = _signature(path.stat())
    digest = _sha(path)
    meta = FFProbeWrapper.probe_video(str(path))
    if (
        meta.width < 1920
        or meta.height < 1080
        or meta.width <= meta.height
        or not meta.has_audio
        or not math.isfinite(meta.duration_seconds)
        or meta.duration_seconds <= 0
        or not math.isfinite(meta.fps)
        or meta.fps <= 0
    ):
        raise DailySessionError("Source must be native 1080p+ landscape with audio.")
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        check=False,
        timeout=12 * 60 * 60,
    )
    if result.returncode or before != _signature(path.stat()) or digest != _sha(path):
        raise DailySessionError("Source failed complete decoding or changed during verification.")
    return {
        "path": str(path),
        "sha256": digest,
        "width": meta.width,
        "height": meta.height,
        "duration_seconds": meta.duration_seconds,
        "fps": meta.fps,
        "has_audio": True,
    }


def _validate_review(store, state, receipt) -> tuple[dict, dict]:
    source = state.get("source") or {}
    if (
        state.get("phase") not in _FINAL
        or state.get("status") not in _FINAL
        or state.get("compilation")
        or not _aware(state.get("ended_at"))
        or receipt.get("schema") != 1
        or receipt.get("reviewer") != "owner_cli"
        or receipt.get("channel_id") != store.channel_id
        or receipt.get("session_id") != state["session_id"]
        or receipt.get("live_id") != state.get("live_id")
        or receipt.get("source_sha256") != source.get("sha256")
        or receipt.get("receipt_sha256") != state.get("weekly_source_review_sha256")
        or receipt.get("receipt_sha256")
        != _hash({k: v for k, v in receipt.items() if k != "receipt_sha256"})
    ):
        raise DailySessionError("Missing or mismatched owner source review.")
    origin = receipt.get("native_origin") or {}
    if (
        origin.get("kind") not in {"original_capture", "official_export"}
        or not isinstance(origin.get("format_reference"), str)
        or not origin["format_reference"].strip()
    ):
        raise DailySessionError("Missing capture/export native-format reference.")
    artifact = _owned_file(store, state, origin["evidence_path"])
    if _sha(artifact) != origin.get("evidence_sha256"):
        raise DailySessionError("Native-format evidence changed.")
    path = _owned_file(store, state, source["path"])
    actual = _actual_media(path)
    if (
        actual["sha256"] != receipt["source_sha256"]
        or any(actual[k] != origin.get(k) for k in ("width", "height", "fps"))
        or actual["duration_seconds"] != receipt.get("duration_seconds")
    ):
        raise DailySessionError("Actual media does not match native-format review.")
    evidence = {
        **receipt,
        "width": actual["width"],
        "height": actual["height"],
        "owner_verified": True,
        "native_verified": True,
        "decode_verified": True,
        "audio_verified": True,
        "editorial_reviewed": True,
    }
    if not _source(state, evidence):
        raise DailySessionError("Reviewed segments invalid, overlapping, or out of range.")
    return actual, evidence


def record_weekly_source_review(
    store,
    session_id: str,
    *,
    provenance_path: Path,
    capture_kind: str,
    format_reference: str,
    segments: list[dict],
    owner_confirmed: bool = False,
    expected_live_id: str | None = None,
    expected_source_sha256: str | None = None,
) -> dict:
    """Persist a review ONLY on explicit owner confirmation of exact original/export.

    The owner must have independently inspected the capture/export format evidence
    and watched/listened to every listed segment. A probe alone cannot show lack of
    prior upscaling; the original-format reference and evidence are retained for audit.
    This is not a publication order.
    """
    if owner_confirmed is not True or store.channel_id != BERTO_CHANNEL:
        raise DailySessionError("Explicit owner native-source/editorial review required.")
    if (
        capture_kind not in {"original_capture", "official_export"}
        or not isinstance(format_reference, str)
        or not format_reference.strip()
    ):
        raise DailySessionError("Original capture/export evidence required.")
    with store.lock(session_id):
        state = store.load(session_id)
        if (
            state.get("phase") not in _FINAL
            or state.get("status") not in _FINAL
            or not _aware(state.get("ended_at"))
            or state.get("compilation")
        ):
            raise DailySessionError("Only a finished own live qualifies.")
        source = state.get("source") or {}
        if (expected_live_id is not None and expected_live_id != state.get("live_id")) or (
            expected_source_sha256 is not None and expected_source_sha256 != source.get("sha256")
        ):
            raise DailySessionError("Review targets a different live or source hash.")
        path = _owned_file(store, state, source["path"])
        actual = _actual_media(path)
        if actual["sha256"] != source.get("sha256"):
            raise DailySessionError("Source has changed since session ingestion.")
        artifact = _owned_file(store, state, provenance_path)
        if artifact == path or not artifact.stat().st_size:
            raise DailySessionError("A separate capture/export evidence artifact is required.")
        data = {
            "schema": 1,
            "reviewer": "owner_cli",
            "channel_id": store.channel_id,
            "session_id": session_id,
            "live_id": state["live_id"],
            "source_sha256": actual["sha256"],
            "duration_seconds": actual["duration_seconds"],
            "native_origin": {
                "kind": capture_kind,
                "format_reference": format_reference,
                "evidence_path": str(artifact),
                "evidence_sha256": _sha(artifact),
                **{k: actual[k] for k in ("width", "height", "fps")},
            },
            "segments": segments,
        }
        data["receipt_sha256"] = _hash(data)
        state["weekly_source_review_sha256"] = data["receipt_sha256"]
        _, evidence = _validate_review(store, state, data)
        write_json(store.directory(session_id) / REVIEW_FILE, data)
        # A standalone review JSON never suffices: bind it to the trusted
        # daily-session record. A crash between writes fails closed.
        store.save(state)
        return evidence


def _week(ended):
    return ended.date() - timedelta(days=(ended.weekday() + 1) % 7)


def execute_weekly(
    store,
    part_ids,
    *,
    target_minutes=None,
    weekly_mode="single",
    minimum_reviewed_seconds=None,
    quality_minimum_reason=None,
    now=None,
    renderer=None,
):
    """Actual Berto entrypoint: reserve weekly mode then assemble exact reviewed cuts."""
    from src.application.services.daily_gameplay_gigante import _prepare_verified_weekly_window

    now = now or datetime.now(SAO_PAULO)
    ids = list(part_ids)
    if not ids or len(set(ids)) != len(ids):
        raise DailySessionError("Unique source-session IDs required.")
    states = store.all()
    requested = [store.load(sid) for sid in ids]
    ended = [_aware(s.get("ended_at")) for s in requested]
    if any(v is None for v in ended) or len({_week(v) for v in ended}) != 1:
        raise DailySessionError(
            "Source sessions must belong to one closed Sunday–Saturday BRT week."
        )
    week_start = _week(ended[0])
    if now.astimezone(SAO_PAULO).date() < week_start + timedelta(days=7):
        return {"status": "WAITING_WEEK_CLOSE", "plans": []}
    if target_minutes is not None and not 15 <= target_minutes <= 25:
        raise DailySessionError("Weekly target must be between 15 and 25 minutes.")
    minimum = minimum_reviewed_seconds if minimum_reviewed_seconds is not None else 15 * 60
    if type(minimum) not in (int, float) or not math.isfinite(minimum) or not 60 <= minimum <= 900:
        raise DailySessionError("Weekly minimum reviewed seconds must be between 60 and 900.")
    if minimum < 900 and (
        not isinstance(quality_minimum_reason, str) or not quality_minimum_reason.strip()
    ):
        raise DailySessionError(
            "A shorter reviewed editorial minimum requires an explicit quality reason."
        )
    if minimum == 900 and quality_minimum_reason is not None:
        raise DailySessionError(
            "Quality minimum reason applies only to a shorter reviewed minimum."
        )
    decision = {
        "minimum_reviewed_seconds": minimum,
        "quality_minimum_reason": quality_minimum_reason.strip()
        if quality_minimum_reason
        else None,
    }
    review_evidence, actuals, excluded = [], {}, []
    for state in states:
        stamp = _aware(state.get("ended_at"))
        if stamp is None or _week(stamp) != week_start or state.get("compilation"):
            continue
        try:
            review_path = store.directory(state["session_id"]) / REVIEW_FILE
            if review_path.is_symlink():
                raise DailySessionError("Review file cannot be a symbolic link.")
            receipt = read_json(review_path)
            actual, evidence = _validate_review(store, state, receipt)
            actuals[state["session_id"]] = actual
            review_evidence.append(evidence)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            excluded.append({"session_id": state["session_id"], "reason": type(exc).__name__})
    # One review can never be silently substituted for explicitly selected sources.
    if any(sid not in actuals for sid in ids):
        return {"status": "MISSING_SOURCE_REVIEW", "plans": [], "excluded": excluded}
    # Include eligible reviewed sessions across the whole week so separate calls
    # cannot quietly create partial overlapping compilations.
    reservation_dir = store.root / ".weekly-compilations"
    key = hashlib.sha256(f"{store.channel_id}:{week_start.isoformat()}".encode()).hexdigest()
    with file_lock(reservation_dir / (key + ".lock")):
        path = reservation_dir / (key + ".json")
        old = read_json(path) if path.exists() else {}
        previous = old.get("plans", [])
        if path.exists() and (
            not previous
            or old.get("channel_id") != store.channel_id
            or old.get("week_start") != week_start.isoformat()
        ):
            raise DailySessionError("Invalid weekly reservation; manual audit required.")
        if (
            previous
            and old.get(
                "editorial_minimum",
                {"minimum_reviewed_seconds": 900, "quality_minimum_reason": None},
            )
            != decision
        ):
            return {"status": "RESERVATION_CONFLICT", "plans": []}
        plan = plan_weekly_compilation(
            states,
            review_evidence,
            channel_id=store.channel_id,
            week_start=week_start,
            now=now,
            minimum_reviewed_seconds=minimum,
            mode=weekly_mode,
            existing_manifests=previous,
        )
        if plan["status"] != "PLAN_ONLY":
            return plan
        if any(
            sum(s["reviewed_seconds"] for s in item["sources"]) > (target_minutes or 25) * 60
            for item in plan["plans"]
        ):
            return {**plan, "status": "REVIEW_SELECTION_TOO_LONG"}
        selected_ids = {
            source["session_id"] for item in plan["plans"] for source in item["sources"]
        }
        # Historical compilations are not automatically converted into weekly
        # reservations. If they use the same parts, require manual reconciliation.
        if any(
            (state.get("compilation") or {}).get("kind") == "gameplay_gigante"
            and selected_ids.intersection((state.get("compilation") or {}).get("parts", []))
            for state in store.all()
        ):
            return {**plan, "status": "LEGACY_COMPILATION_RECONCILIATION_REQUIRED"}
        if not previous:
            write_json(
                path,
                {
                    "schema": 1,
                    "channel_id": store.channel_id,
                    "week_start": week_start.isoformat(),
                    "editorial_minimum": decision,
                    "plans": plan["plans"],
                },
            )
        results = []
        for item in plan["plans"]:
            actuals_for_window = {}
            for source in item["sources"]:
                sid = source["session_id"]
                state = store.load(sid)
                review_path = store.directory(sid) / REVIEW_FILE
                if review_path.is_symlink():
                    raise DailySessionError("Review file cannot be a symbolic link.")
                receipt = read_json(review_path)
                fresh, fresh_evidence = _validate_review(store, state, receipt)
                if (
                    fresh["sha256"] != source["source_sha256"]
                    or _source(state, fresh_evidence) != source
                ):
                    raise DailySessionError("Reserved source changed; no rendering.")
                actuals_for_window[sid] = fresh
            results.append(
                _prepare_verified_weekly_window(store, item, actuals_for_window, renderer=renderer)
            )
        return {
            **plan,
            "status": "READY_FOR_REVIEW"
            if all(row["status"] == "READY_FOR_REVIEW" for row in results)
            else "RESERVED",
            "results": results,
        }
