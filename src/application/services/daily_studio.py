"""Safe planning and execution boundary for daily YouTube Studio tasks.

Planning is local and side-effect free. Execution is pending unless a caller
injects an adapter that explicitly opts in, declares verified operation
support, validates the exact channel/video target, and provides readback.
This module never starts or controls a browser itself.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SUPPORTED = {"related_video", "card", "end_screen", "pinned_comment", "cover", "trim"}
_VIDEO_KINDS = {"video", "long", "live", "cuts", "gameplay"}


# Spec 033 / RF15: documentation establishes a possible route, not channel access.
_CAPABILITY_ROUTES = {
    "metadata": "API",
    "chapters": "API",
    "playlist": "API",
    "captions": "API",
    "cover": "API",
    "card": "STUDIO_ASSISTED",
    "end_screen": "STUDIO_ASSISTED",
    "related_video": "STUDIO_ASSISTED",
    "ab_test": "STUDIO_ASSISTED",
    "trim": "PROHIBITED",
}
_CAPABILITY_KINDS = {
    "short": "short",
    "shorts": "short",
    "live": "live",
    "live_active": "live",
    "live_replay": "live_replay",
    "vod": "live_replay",
    "video": "long",
    "long": "long",
    "gameplay": "long",
    "cuts": "long",
}


def studio_capability_checklist(
    *,
    channel_id: str,
    video_id: str,
    kind: str,
    target_evidence: Mapping[str, Any] | None = None,
    capabilities: Mapping[str, Mapping[str, Any]] | None = None,
    artifacts: Mapping[str, Any] | None = None,
) -> list[dict]:
    """Produce optional ID-bound tasks, never an executable authorization.

    Evidence must come from a current authenticated read of the exact target.
    Capability receipts must bind that target and the documented route. The
    caller is responsible for their provenance and freshness. Even confirmed
    capability requires separate exact approval, snapshot and field readback.
    No credentials, visibility changes, UI access or edits to media here.
    """
    if not isinstance(channel_id, str) or not channel_id.strip():
        raise ValueError("channel_id cannot be empty")
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        raise ValueError("video_id must be an 11-character YouTube video ID")
    normalized = _CAPABILITY_KINDS.get(kind.strip().lower())
    if normalized is None:
        raise ValueError("Formato de vídeo inválido.")
    target = {"channel_id": channel_id, "video_id": video_id}
    observed = dict(target_evidence or {})
    observed_kind = _CAPABILITY_KINDS.get(str(observed.get("kind", "")).lower())
    bound = (
        all(observed.get(key) == value for key, value in target.items())
        and observed_kind == normalized
        and observed.get("authenticated") is True
        and bool(observed.get("evidence"))
    )
    access = capabilities or {}
    data = artifacts or {}
    duration = observed.get("duration_seconds")
    end_screen_duration_ok = (
        isinstance(duration, (float, int))
        and not isinstance(duration, bool)
        and 25 <= duration < float("inf")
    )
    processed = observed.get("processing_status") == "succeeded"
    privacy = observed.get("privacy")
    not_for_kids = observed.get("made_for_kids") is False
    eligible = {
        "metadata": (True, "Metadados específicos e revisados."),
        "playlist": (True, "Playlist própria, ID e vínculo verificados."),
        "chapters": (
            normalized in {"long", "live_replay"} and processed,
            "Capítulos em vídeo processado, 00:00, >=3 trechos de >=10s.",
        ),
        "captions": (
            normalized != "live" and processed,
            "Faixa preparada e conferida, após processamento.",
        ),
        "cover": (
            normalized != "short" or processed,
            "Capa revisada; Short somente após processamento e capacidade confirmada.",
        ),
        "card": (
            normalized in {"long", "live_replay"} and processed and not_for_kids,
            "Card contextual em vídeo elegível, com tempo e destino verificados.",
        ),
        "end_screen": (
            normalized in {"long", "live_replay"}
            and processed
            and not_for_kids
            and end_screen_duration_ok,
            "Vídeo elegível >=25s; tela final nos últimos 5–20s.",
        ),
        "related_video": (
            normalized == "short" and processed and observed.get("advanced_features") is True,
            "Short processado com recursos avançados; destino próprio público/não listado.",
        ),
        "ab_test": (
            normalized == "long" and processed and privacy == "public" and not_for_kids,
            "Long-form público elegível, até 3 variantes, aprovação específica e amostra.",
        ),
        "trim": (False, "Preservar mídia integral; editar derivados apenas localmente."),
    }
    tasks = []
    for name, route in _CAPABILITY_ROUTES.items():
        receipt = access.get(name) or {}
        # The verified desktop Short-cover route is possible if API is unavailable.
        if name == "cover" and normalized == "short" and receipt.get("route") == "STUDIO_ASSISTED":
            route = "STUDIO_ASSISTED"
        applicable, condition = eligible[name]
        if name == "trim" or (
            (
                name in {"chapters", "card", "end_screen"}
                and normalized not in {"long", "live_replay"}
            )
            or (name == "captions" and normalized == "live")
            or (name == "related_video" and normalized != "short")
            or (name == "ab_test" and normalized != "long")
        ):
            status, reason = "NOT_APPLICABLE", condition
        elif not bound:
            status, reason = "PENDING", "Alvo/canal/formato e acesso autenticado não confirmados."
        elif not applicable:
            status, reason = "NOT_AVAILABLE", condition
        elif not (
            receipt.get("route") == route
            and receipt.get("verified") is True
            and all(receipt.get(key) == value for key, value in target.items())
            and bool(receipt.get("evidence"))
        ):
            status, reason = "NOT_AVAILABLE", "Capacidade desta operação não confirmada neste alvo."
        else:
            status = "PENDING"
            reason = "Capacidade confirmada; falta autorização e validação do payload exato."
        tasks.append(
            {
                "operation": name,
                "route": route,
                "mode": "CAPABILITY_CHECKLIST_ONLY",
                "required": False,
                "status": status,
                "target": target.copy(),
                "kind": normalized,
                "payload": deepcopy(data.get(name, {})),
                "reason": reason,
                "preconditions": [condition, "Autorização exata, snapshot e readback por campo."],
                "studio_url": f"https://studio.youtube.com/video/{video_id}/"
                + ("editor" if name in {"card", "end_screen", "trim"} else "edit"),
            }
        )
    return tasks


def load_studio_adapter() -> Any:
    """Load the operator-configured adapter. Its factory only constructs the adapter."""
    configuration = os.getenv("DAILY_STUDIO_ADAPTER", "").strip()
    if not configuration:
        return None
    module, _, factory_name = configuration.partition(":")
    if (
        not all(part.isidentifier() for part in module.split("."))
        or not factory_name.isidentifier()
    ):
        raise ValueError("DAILY_STUDIO_ADAPTER deve usar módulo:fábrica.")
    factory = getattr(import_module(module), factory_name)
    if not callable(factory):
        raise ValueError("A fábrica configurada para o Studio não é executável.")
    return factory()


def _timecode(seconds: int | float) -> str:
    """Format a supplied/probed offset as exact ``HH:MM:SS.mmm`` timecode."""
    milliseconds = round(float(seconds) * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    whole_seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{milliseconds:03d}"


def _sha256_file(path: str | Path) -> str:
    """Hash the artifact immediately before a Studio write."""
    with Path(path).open("rb") as artifact:
        return hashlib.file_digest(artifact, "sha256").hexdigest()


def plan_daily_studio(
    *,
    kind: str,
    live_id: str | None,
    required: Sequence[str] = (),
    artifacts: Mapping[str, Any] | None = None,
) -> list[dict]:
    """Return a serializable plan; names in ``required`` are hard requirements.

    Shorts include an optional related-video opportunity by default. Cuts and
    gameplay include an optional card opportunity when ``live_id`` is present.
    Any target ID remains a candidate until the adapter verifies ownership and
    visibility. Card time is supplied explicitly or derived from a probed
    rendered duration; no fixed timestamp is guessed. Artifact metadata may
    supply ``cover_path`` plus ``cover_sha256``, the selected exact
    ``comment_id``, ``card_time_seconds``, ``rendered_duration_seconds``,
    ``end_screen_target_video_id``, ``trim_start_seconds``, and
    ``trim_end_seconds``. An operation is required only when its name appears
    in ``required``; artifact-driven cover and pin operations are optional by
    default.
    """
    normalized_kind = kind.strip().lower()
    if normalized_kind not in {"short", "shorts", "video", "long", "live", "cuts", "gameplay"}:
        raise ValueError("Formato de vídeo inválido.")
    requested = tuple(required)
    unknown = set(requested) - _SUPPORTED
    if unknown:
        raise ValueError(f"unsupported Studio operation(s): {', '.join(sorted(unknown))}")
    is_short = normalized_kind in {"short", "shorts"}
    artifact_data = dict(artifacts or {})
    names: list[str] = []
    if is_short:
        names.append("related_video")
    if artifact_data.get("cover_path") or artifact_data.get("art_path"):
        names.append("cover")
    if artifact_data.get("comment_id") or "pinned_comment" in requested:
        names.append("pinned_comment")
    if normalized_kind in {"cuts", "gameplay"} and live_id:
        names.append("card")
    if normalized_kind in _VIDEO_KINDS and "end_screen" not in names:
        names.append("end_screen")
    names.extend(requested)
    names = list(dict.fromkeys(names))
    operations: list[dict] = []
    for name in names:
        is_required = name in requested
        operation: dict[str, Any] = {
            "operation": name,
            "required": is_required,
            "status": "PENDING",
            "target": {"channel_id": None, "video_id": None},
            "payload": {},
            "reason": "No verified and explicitly allowed Studio adapter was supplied.",
        }
        if name == "related_video":
            operation["payload"] = {"related_video_id": live_id}
            operation["preconditions"] = [
                "candidate ownership must match the target channel",
                "candidate privacy must be public or unlisted",
            ]
        elif name == "card":
            target_id = live_id or artifact_data.get("target_video_id")
            operation["payload"] = {"target_video_id": target_id}
            card_time = artifact_data.get("card_time_seconds")
            rendered_duration = artifact_data.get("rendered_duration_seconds")
            if isinstance(card_time, (int, float)) and card_time >= 0:
                operation["payload"]["display_time_seconds"] = float(card_time)
                operation["payload"]["display_timecode"] = _timecode(card_time)
                operation["time_source"] = "explicit"
            elif isinstance(rendered_duration, (int, float)) and rendered_duration > 0:
                proposed_time = round(float(rendered_duration) * 0.75, 3)
                operation["payload"]["display_time_seconds"] = proposed_time
                operation["payload"]["display_timecode"] = _timecode(proposed_time)
                operation["time_source"] = "probed_rendered_duration_75_percent"
            else:
                operation["status"] = "PENDING"
                operation["reason"] = (
                    "Card opportunity needs an explicit time or probed rendered duration."
                )
            operation["preconditions"] = [
                "target video must be verified as same-channel public",
                "display time must be explicit or derived from probed rendered duration",
            ]
        elif name == "end_screen":
            operation["payload"] = {
                "target_video_id": artifact_data.get("end_screen_target_video_id")
            }
            start = artifact_data.get("end_screen_start_seconds")
            end = artifact_data.get("end_screen_end_seconds")
            duration = artifact_data.get("rendered_duration_seconds")
            if (
                isinstance(start, (int, float))
                and isinstance(end, (int, float))
                and isinstance(duration, (int, float))
                and duration >= 25
                and duration - 20 <= start < end <= duration
                and end - start >= 5
            ):
                operation["payload"].update(
                    {
                        "start_seconds": float(start),
                        "end_seconds": float(end),
                        "start_timecode": _timecode(start),
                        "end_timecode": _timecode(end),
                    }
                )
                operation["time_source"] = "explicit"
            elif (
                start is None
                and end is None
                and isinstance(duration, (int, float))
                and duration >= 25
            ):
                start = max(0.0, float(duration) - 20.0)
                operation["payload"].update(
                    {
                        "start_seconds": start,
                        "end_seconds": float(duration),
                        "start_timecode": _timecode(start),
                        "end_timecode": _timecode(duration),
                    }
                )
                operation["time_source"] = "probed_rendered_duration_final_20_seconds"
            operation["preconditions"] = [
                "use the last 5–20 seconds of a video at least 25 seconds long"
            ]
        elif name == "cover":
            cover_path = artifact_data.get("cover_path") or artifact_data.get("art_path")
            operation["payload"] = {
                "art_path": cover_path,
                "expected_sha256": artifact_data.get("cover_sha256"),
            }
            operation["reason"] = (
                "Optional Short cover is planned from the attached art path; Studio permission is unverified."
            )
        elif name == "pinned_comment":
            operation["payload"] = {"comment_id": artifact_data.get("comment_id")}
            operation["preconditions"] = [
                "pin an existing exact comment_id; never create a comment"
            ]
        elif name == "trim":
            start, end = (
                artifact_data.get("trim_start_seconds"),
                artifact_data.get("trim_end_seconds"),
            )
            if (
                isinstance(start, (int, float))
                and isinstance(end, (int, float))
                and 0 <= start < end
            ):
                operation["payload"] = {
                    "start_seconds": float(start),
                    "end_seconds": float(end),
                    "start_timecode": _timecode(start),
                    "end_timecode": _timecode(end),
                }
                operation["trim_proposal"] = {
                    "start_timecode": _timecode(start),
                    "end_timecode": _timecode(end),
                    "status": "PROPOSAL_ONLY",
                }
            operation["preconditions"] = [
                "show a preview before applying",
                "require exact human confirmation with HH:MM:SS.mmm timecodes",
            ]
        if normalized_kind == "live" and name == "trim":
            operation["preserve_original"] = True
            operation["status"] = "BLOCKED"
            operation["reason"] = "Live original deve ser preservada integralmente."
        operations.append(operation)
    return operations


def run_daily_studio(
    operations: list[dict], *, channel_id: str, video_id: str, surface: Any = None
) -> list[dict]:
    """Execute only through an explicit, verified adapter; otherwise stay pending.

    Adapter contract: ``allowed is True``, ``verified is True``, and a
    non-empty ``verification_evidence`` value,
    ``authenticated_browser_authorized is True``; ``allowed_operations`` and
    ``verified_operations`` contain the operation name; and methods
    ``check_target(channel_id, video_id)``, ``execute(operation, channel_id,
    video_id)``, ``verify_existing_comment(comment_id, channel_id, video_id)``,
    and ``readback(operation, result, channel_id, video_id)``.
    These methods are synchronous; async adapters should wrap their own
    synchronous boundary before being injected here.
    """
    if not _VIDEO_ID.fullmatch(video_id):
        raise ValueError("video_id must be an 11-character YouTube video ID")
    if not channel_id.strip():
        raise ValueError("channel_id cannot be empty")
    results = deepcopy(operations)
    adapter = surface
    for item in results:
        name = item.get("operation")
        bound_target = item.get("target") or {}
        if any(
            bound_target.get(key) is not None and bound_target[key] != value
            for key, value in (("channel_id", channel_id), ("video_id", video_id))
        ):
            item.update(
                status="BLOCKED", reason="Studio plan target does not match the requested target."
            )
            continue
        if item.get("mode") == "CAPABILITY_CHECKLIST_ONLY":
            # No capability receipt is an authorization to call an adapter.
            continue
        if item.get("preserve_original") is True:
            item.update(status="BLOCKED", reason="Original live must remain intact.")
            continue
        item["target"] = {"channel_id": channel_id, "video_id": video_id}
        editor = "editor" if name in {"card", "end_screen", "trim"} else "edit"
        item["studio_url"] = f"https://studio.youtube.com/video/{video_id}/{editor}"
        if name not in _SUPPORTED:
            item.update(status="BLOCKED", reason="Unknown Studio operation.")
            continue
        from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

        if channel_id == BERTO_EDITORIAL_CHANNEL_ID:
            # Spec 033 allows assisted Studio only; a legacy configured adapter
            # cannot imply permission to automate the reference channel.
            item.update(
                status="PENDING",
                reason="Studio assistido: exige autorização e readback específicos.",
            )
            continue
        if adapter is None:
            item.update(status="PENDING", reason="No Studio adapter supplied.")
            continue
        allowed = getattr(adapter, "allowed", False) is True
        verified = getattr(adapter, "verified", False) is True
        permission_evidence = getattr(adapter, "verification_evidence", None)
        browser_auth = getattr(adapter, "authenticated_browser_authorized", False) is True
        allowed_ops = getattr(adapter, "allowed_operations", ())
        verified_ops = getattr(adapter, "verified_operations", ())
        if not (
            allowed
            and verified
            and permission_evidence
            and browser_auth
            and name in allowed_ops
            and name in verified_ops
        ):
            item.update(
                status="PENDING",
                reason="Adapter is not explicitly allowed and verified for this operation.",
            )
            continue
        check_target = getattr(adapter, "check_target", None)
        execute = getattr(adapter, "execute", None)
        readback = getattr(adapter, "readback", None)
        if not (callable(check_target) and callable(execute) and callable(readback)):
            item.update(
                status="PENDING", reason="Adapter lacks target check, execution, or readback."
            )
            continue
        try:
            if check_target(channel_id, video_id) is not True:
                item.update(status="BLOCKED", reason="Adapter target check failed.")
                continue
            if name == "related_video":
                candidate_id = item.get("payload", {}).get("related_video_id")
                eligibility = getattr(adapter, "verify_related_video_eligibility", None)
                if not _VIDEO_ID.fullmatch(candidate_id or ""):
                    item.update(
                        status="PENDING", reason="Related video candidate ID is not available yet."
                    )
                    continue
                if not callable(eligibility):
                    item.update(
                        status="PENDING",
                        reason="Related video eligibility verifier is unavailable.",
                    )
                    continue
                candidate_evidence = eligibility(candidate_id, channel_id)
                if not (
                    isinstance(candidate_evidence, dict)
                    and candidate_evidence.get("channel_id") == channel_id
                    and candidate_evidence.get("privacy") in {"public", "unlisted"}
                ):
                    item.update(
                        status="BLOCKED",
                        reason="Related video must be verified as same-channel public or unlisted.",
                    )
                    continue
            if name in {"card", "end_screen"}:
                target_id = item.get("payload", {}).get("target_video_id")
                eligibility = getattr(adapter, "verify_related_video_eligibility", None)
                visibility = {"public"} if name == "card" else {"public", "unlisted"}
                if (
                    not _VIDEO_ID.fullmatch(target_id or "")
                    or not callable(eligibility)
                    or not isinstance((target_evidence := eligibility(target_id, channel_id)), dict)
                    or target_evidence.get("channel_id") != channel_id
                    or target_evidence.get("privacy") not in visibility
                ):
                    item.update(
                        status="PENDING",
                        reason="Studio target visibility or channel eligibility could not be verified.",
                    )
                    continue
                if name == "end_screen" and not (
                    item.get("payload", {}).get("start_timecode")
                    and item.get("payload", {}).get("end_timecode")
                ):
                    item.update(
                        status="PENDING",
                        reason="End screen needs explicit timing or probed rendered duration.",
                    )
                    continue
            if name == "pinned_comment":
                comment_id = item.get("payload", {}).get("comment_id")
                verify_comment = getattr(adapter, "verify_existing_comment", None)
                if not comment_id:
                    item.update(
                        status="BLOCKED",
                        reason="An exact existing comment_id is required; comments are never created.",
                    )
                    continue
                if not callable(verify_comment):
                    item.update(
                        status="PENDING",
                        reason="Pin requires an exact comment_id and existing-comment verifier.",
                    )
                    continue
                comment_evidence = verify_comment(comment_id, channel_id, video_id)
                if not (
                    isinstance(comment_evidence, dict)
                    and comment_evidence.get("comment_id") == comment_id
                    and comment_evidence.get("channel_id") == channel_id
                    and comment_evidence.get("video_id") == video_id
                    and comment_evidence.get("exists") is True
                ):
                    item.update(
                        status="BLOCKED",
                        reason="The exact comment_id was not verified as existing on the target video.",
                    )
                    continue
            if name == "cover":
                art_path = item.get("payload", {}).get("art_path")
                expected_hash = item.get("payload", {}).get("expected_sha256")
                if (
                    not art_path
                    or not isinstance(expected_hash, str)
                    or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash)
                ):
                    item.update(
                        status="PENDING", reason="Cover requires art_path and its expected SHA-256."
                    )
                    continue
            if name == "card" and not item.get("payload", {}).get("display_timecode"):
                item.update(
                    status="PENDING",
                    reason="Card requires an explicit time or probed rendered duration.",
                )
                continue
            if name == "trim":
                payload = item.get("payload", {})
                start, end = payload.get("start_seconds"), payload.get("end_seconds")
                phrase = (
                    f"CONFIRM_TRIM {video_id} "
                    f"{_timecode(start) if isinstance(start, (int, float)) else start} "
                    f"{_timecode(end) if isinstance(end, (int, float)) else end}"
                )
                preview = getattr(adapter, "preview_trim", None)
                if (
                    not isinstance(start, (int, float))
                    or not isinstance(end, (int, float))
                    or start < 0
                    or end <= start
                    or not callable(preview)
                    or preview(channel_id, video_id, start, end) is not True
                    or item.get("human_confirmation") != phrase
                ):
                    item.update(
                        status="PENDING",
                        reason=f"Trim requires a successful preview and exact confirmation: {phrase}",
                    )
                    continue
            if name == "cover":
                try:
                    current_hash = _sha256_file(item["payload"]["art_path"])
                except OSError as exc:
                    item.update(
                        status="FAILED",
                        reason=f"Cover artifact cannot be rechecked: {type(exc).__name__}",
                    )
                    continue
                if current_hash.lower() != item["payload"]["expected_sha256"].lower():
                    item.update(
                        status="BLOCKED",
                        reason="Cover artifact SHA-256 changed after planning; refusing Studio write.",
                    )
                    continue
            already_applied = getattr(adapter, "already_applied", None)
            if (
                name != "trim"
                and callable(already_applied)
                and already_applied(item, channel_id, video_id) is True
            ):
                item.update(status="VERIFIED", reason="O Studio já confirma os valores exatos.")
                continue
            applied = execute(item, channel_id, video_id)
            verified_readback = readback(item, applied, channel_id, video_id)
            if verified_readback is not True:
                item.update(
                    status="FAILED", reason="Studio readback did not verify the requested state."
                )
                continue
            item.update(
                status="VERIFIED",
                reason="Adapter readback verified the requested state.",
                result=applied,
            )
        except Exception as exc:  # optional operations should not stop siblings
            item.update(status="FAILED", reason=f"Adapter operation failed: {type(exc).__name__}")
    return results


def _public_since(
    session: Mapping[str, Any], row: Mapping[str, Any], now: datetime
) -> datetime | None:
    """When a published candidate became public; None while private or unknown."""
    status = (row.get("result") or {}).get("status")
    try:
        if status == "SCHEDULED":
            scheduled = str((row.get("release") or {}).get("publish_at"))
            when = datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
            # Until its schedule the video is private and the Studio does not offer it.
            return when if when <= now else None
        if status == "PUBLISHED":
            # Made public at once: the session day is the closest date on record.
            return datetime.fromisoformat(str(session.get("date"))).replace(tzinfo=UTC)
    except (TypeError, ValueError):  # unreadable or naive timestamp
        return None
    return None


def related_video_tasks(
    shorts: Sequence[Mapping[str, Any]],
    *,
    sessions: Sequence[Mapping[str, Any]] = (),
    now: datetime | None = None,
) -> list[dict]:
    """Manual Studio task "Vídeo relacionado" for each published Short.

    ``shorts`` rows carry ``candidate_id``, the Short's ``video_id`` and its
    source ``live_id``. The target is the most recent ``gameplay`` candidate
    already public in ``sessions`` (the weekly video); without one, the source
    live of each Short. Pure: nothing is written and no input is changed.
    """
    now = now or datetime.now(UTC)
    weekly: tuple[datetime, str, Any] | None = None
    for session in sessions:
        for row in (session.get("candidates") or {}).values():
            if row.get("kind") != "gameplay":
                continue
            video_id = str((row.get("result") or {}).get("video_id") or "")
            since = _public_since(session, row, now)
            if since and _VIDEO_ID.fullmatch(video_id) and (weekly is None or since > weekly[0]):
                weekly = (since, video_id, row.get("title"))
    tasks: list[dict] = []
    for short in shorts:
        video_id = str(short.get("video_id") or "")
        target = weekly[1] if weekly else str(short.get("live_id") or "")
        if (
            video_id == target
            or not _VIDEO_ID.fullmatch(video_id)
            or not _VIDEO_ID.fullmatch(target)
        ):
            continue
        edit_url = f"https://studio.youtube.com/video/{video_id}/edit"
        related_url = f"https://youtu.be/{target}"
        label = "o vídeo da semana mais recente" if weekly else "a live de origem"
        tasks.append(
            {
                "task": "Vídeo relacionado",
                "candidate_id": short.get("candidate_id"),
                "video_id": video_id,
                "edit_url": edit_url,
                "related_video_id": target,
                "related_video_url": related_url,
                "related_video_title": weekly[2] if weekly else None,
                "target": "weekly_video" if weekly else "source_live",
                "manual_task": "Definir o vídeo relacionado do Short no YouTube Studio "
                f"({edit_url}): {related_url} ({label}).",
            }
        )
    return tasks


__all__ = [
    "plan_daily_studio",
    "related_video_tasks",
    "run_daily_studio",
    "studio_capability_checklist",
]
