"""Alcance (impressões) e CTR por vídeo a partir do relatório channel_reach_basic_a1.

Os valores vão para o ledger ``channel_performance`` (um dos seis ledgers fixos do
contrato), com chaves ``reach:<video_id>:impressions`` e ``reach:<video_id>:ctr``.
Valor ausente fica sem gravar: nunca se inventa 0.
"""

from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime
from pathlib import Path

from src.application.services.learning.ledger_store import load_ledger, record_observation

LEDGER_NAME = "channel_performance"
SOURCE = "youtube_reporting_reach"
KEY_PREFIX = "reach:"
METRICS = ("impressions", "ctr")

COL_DATE = "date"
COL_VIDEO = "video_id"
COL_IMPRESSIONS = "video_thumbnail_impressions"
COL_CTR = "video_thumbnail_impressions_ctr"


def _to_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


def _to_ratio(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw.strip())
    except (ValueError, AttributeError):
        return None
    return value if math.isfinite(value) else None


def _iso_date(raw: str | None) -> str | None:
    """Turn AAAAMMDD into AAAA-MM-DD; keep other non-empty values as they are."""
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if len(value) == 8 and value.isdigit():
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return value


def _sum_impressions(items: list[tuple[int | None, float | None]]) -> int | None:
    values = [imp for imp, _ in items if imp is not None]
    return sum(values) if values else None


def _weighted_ctr(items: list[tuple[int | None, float | None]]) -> float | None:
    pairs = [(imp, ctr) for imp, ctr in items if imp is not None and ctr is not None]
    total = sum(imp for imp, _ in pairs)
    if total <= 0:
        return None
    return sum(imp * ctr for imp, ctr in pairs) / total


def parse_reach_csv(text: str) -> list[dict]:
    """
    Parse the channel_reach_basic_a1 CSV into one row per (date, video_id).

    Columns are read by name; missing or extra columns are tolerated. Repeated lines for
    the same date and video are aggregated: impressions are summed and CTR is weighted by
    impressions. Lines without date or video_id are skipped.

    Returns:
        ``[{"date": "AAAA-MM-DD", "video_id": str, "impressions": int|None, "ctr": float|None}]``
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    groups: dict[tuple[str, str], list[tuple[int | None, float | None]]] = {}
    for row in reader:
        day = _iso_date(row.get(COL_DATE))
        video = (row.get(COL_VIDEO) or "").strip()
        if not day or not video:
            continue
        groups.setdefault((day, video), []).append(
            (_to_int(row.get(COL_IMPRESSIONS)), _to_ratio(row.get(COL_CTR)))
        )
    return [
        {
            "date": day,
            "video_id": video,
            "impressions": _sum_impressions(items),
            "ctr": _weighted_ctr(items),
        }
        for (day, video), items in groups.items()
    ]


def record_reach(rows: list[dict], base_dir: Path | str | None = None) -> int:
    """
    Record parsed reach rows in the ``channel_performance`` ledger.

    Idempotent: the evidence id is unique per video, date and metric, so re-running the
    same rows records nothing new. ``None`` values are not written.

    Returns:
        Number of observations newly recorded.
    """
    recorded = 0
    for row in rows:
        video = row.get("video_id")
        day = row.get("date")
        if not video or not day:
            continue
        for metric in METRICS:
            value = row.get(metric)
            if value is None:
                continue
            recorded += record_observation(
                LEDGER_NAME,
                f"{KEY_PREFIX}{video}:{metric}",
                value=value,
                source=SOURCE,
                evidence_id=f"reach:{video}:{day}:{metric}",
                dimensions={"date": day},
                base_dir=base_dir,
            )
    return recorded


def _iso_day(value: date | datetime | str) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return _iso_date(str(value)) or ""


def ctr_by_video(
    base_dir: Path | str | None, start: date | datetime | str, end: date | datetime | str
) -> dict:
    """
    Aggregate recorded reach per video for dates in ``[start, end]`` (inclusive).

    Returns:
        ``{video_id: {"impressions": int|None, "ctr_ponderado": float|None}}``. CTR is
        weighted by impressions across the days; it is None when there is no weight.
    """
    start_s = _iso_day(start)
    end_s = _iso_day(end)
    ledger = load_ledger(LEDGER_NAME, base_dir=base_dir)

    per_video: dict[str, dict[str, dict[str, float]]] = {}
    for key, record in ledger.items():
        if not key.startswith(KEY_PREFIX):
            continue
        video, _, metric = key[len(KEY_PREFIX) :].rpartition(":")
        if not video or metric not in METRICS:
            continue
        for observation in record.get("observations", []):
            value = observation.get("value")
            day = (observation.get("dimensions") or {}).get("date")
            if value is None or not day or not (start_s <= day <= end_s):
                continue
            per_video.setdefault(video, {}).setdefault(day, {})[metric] = value

    result: dict[str, dict] = {}
    for video, days in per_video.items():
        impressions = [d["impressions"] for d in days.values() if "impressions" in d]
        pairs = [
            (d["impressions"], d["ctr"]) for d in days.values() if "impressions" in d and "ctr" in d
        ]
        total = sum(imp for imp, _ in pairs)
        result[video] = {
            "impressions": sum(impressions) if impressions else None,
            "ctr_ponderado": sum(imp * ctr for imp, ctr in pairs) / total if total > 0 else None,
        }
    return result
