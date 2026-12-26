"""Read-only evidence readiness for explicitly selected Shorts (spec 030)."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

ANALYTICS_TZ = ZoneInfo("America/Los_Angeles")
ANALYTICS_LAG_DAYS = 3  # same convention as age_metrics
METRICS = ("views", "engagedViews", "averageViewDuration", "averageViewPercentage")
MAX_IDS = 12
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def window(published_at: str) -> tuple[date, date]:
    instant = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("missing publication timezone")
    start = instant.astimezone(ANALYTICS_TZ).date()
    return start, start + timedelta(days=7)


def metrics_from(row: dict | None) -> dict[str, int | float | None]:
    """Preserve actual numeric zero; reject missing, non-finite and invalid values."""
    result: dict[str, int | float | None] = {}
    row = row if isinstance(row, dict) else {}
    for key in METRICS:
        value = row.get(key)
        if not isinstance(value, (int, float)) or type(value) not in (int, float):
            result[key] = None
            continue
        try:
            result[key] = value if math.isfinite(value) and value >= 0 else None
        except OverflowError:
            result[key] = None
    return result


def cohort_review(target: dict, peers: list[dict], today: date) -> dict:
    """Pure comparison only for independently verified, explicit evidence.

    No caller may derive history or coverage from an aggregate metric row.
    Missing flags default to blocked; never produces an instruction to edit.
    """

    def eligible(item: dict) -> bool:
        if not isinstance(item.get("video_id"), str) or not item["video_id"]:
            return False
        if not all(
            item.get(key) is True
            for key in (
                "own_public_short",
                "coverage_complete",
                "public_history_verified",
                "edit_history_verified",
                "unchanged_window",
                "rest_28d_verified",
            )
        ):
            return False
        if item.get("hold") is not False or item.get("active_experiment") is not False:
            return False
        try:
            start, end = window(item["published_at"])
        except (KeyError, TypeError, ValueError, AttributeError):
            return False
        return (
            item.get("start") == start.isoformat()
            and item.get("end") == end.isoformat()
            and end + timedelta(days=ANALYTICS_LAG_DAYS) <= today
            and all(value is not None for value in metrics_from(item.get("metrics", {})).values())
        )

    result: dict[str, Any] = {
        "status": "BLOCKED",
        "target": target.get("video_id"),
        "median": None,
        "peer_ids": [],
        "target_metrics": metrics_from(target.get("metrics", {})),
    }
    if not eligible(target):
        return {**result, "reason": "evidência do alvo incompleta ou bloqueio ativo"}
    unique: dict[str, dict] = {}
    for peer in peers:
        peer_id = peer.get("video_id")
        if (
            isinstance(peer_id, str)
            and peer_id
            and peer_id != target.get("video_id")
            and eligible(peer)
        ):
            unique.setdefault(peer_id, peer)
    if len(unique) >= MAX_IDS:
        return {**result, "reason": "limite de 12 candidatos excedido"}
    if len(unique) < 3:
        return {**result, "reason": "menos de três pares elegíveis"}
    return {
        **result,
        "status": "REVISAR",
        "peer_ids": list(unique),
        "median": {
            key: median(peer["metrics"][key] for peer in unique.values()) for key in METRICS
        },
        "reason": "comparação descritiva; não autoriza edição nem estabelece causa",
    }


def validate_ids(video_ids: list[str]) -> list[str]:
    ids = list(dict.fromkeys(video_ids))
    if not ids or len(ids) > MAX_IDS or any(not VIDEO_ID.fullmatch(item) for item in ids):
        raise ValueError("informe de 1 a 12 IDs válidos de vídeos")
    return ids


async def inspect_ids(
    youtube, analytics, *, channel_id: str, video_ids: list[str], today: date
) -> dict:
    """Collect explicit-ID diagnostics. Current APIs cannot prove window coverage/history."""
    ids = validate_ids(video_ids)
    if (
        not channel_id
        or (await youtube.get_authenticated_channel()).youtube_channel_id != channel_id
    ):
        return {
            "status": "BLOCKED",
            "reason": "canal autenticado não corresponde ao configurado",
            "items": [],
        }
    items = []
    for video_id in ids:
        row = {
            "video_id": video_id,
            "status": "BLOCKED",
            "classification": "UNKNOWN",
            "metrics": metrics_from({}),
            "coverage": "UNKNOWN",
            "history": "UNKNOWN",
        }
        items.append(row)
        try:
            details = await youtube.get_video_details(video_id)
        except Exception:
            row["reason"] = "falha na leitura de metadados"
            continue
        if details.get("video_id") != video_id or details.get("channel_id") != channel_id:
            row["reason"] = "identidade ou propriedade não confirmada"
            continue
        if details.get("privacy_status") != "public":
            row["reason"] = "vídeo não público"
            continue
        try:
            start, end = window(details["published_at"])
        except (KeyError, TypeError, ValueError, AttributeError):
            row["reason"] = "data de publicação não confirmada"
            continue
        row.update(
            start=start.isoformat(), end=end.isoformat(), published_at=details["published_at"]
        )
        if end + timedelta(days=ANALYTICS_LAG_DAYS) > today:
            row["reason"] = "janela D0–D7 ainda não consolidada"
            continue
        try:
            data = await analytics.get_short_social_metrics(video_id, start, end)
        except Exception:
            row["reason"] = "falha na consulta Analytics Shorts"
            continue
        if data.get("video") != video_id:
            row["reason"] = "classificação oficial não confirmada por ID"
            continue
        row.update(classification="shorts", metrics=metrics_from(data))
        row["reason"] = (
            "cobertura diária, privacidade contínua e histórico de edição/hold/experimento não comprovados"
        )
    return {
        "status": "BLOCKED",
        "mode": "explicit_ids_read_only",
        "items": items,
        "reason": "diagnóstico de prontidão; coorte representativa e histórico ainda não comprovados",
    }
