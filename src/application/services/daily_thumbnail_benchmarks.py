"""One official thumbnail per sampled channel, with reproducible mobile measurements."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from statistics import median
from urllib.parse import urlsplit

from PIL import Image

from src.application.services.daily_visuals import map_visual_bytes
from src.infrastructure.youtube.thumbnail_fetch import (
    fetch_official_thumbnail,
    is_official_thumbnail_url,
)

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_SCHEMA_VERSION = 1
_FORMATS = {"live": "live", "short": "short", "cuts": "edited_video", "gameplay": "edited_video"}


def _thumbnail_url(reference: dict) -> str | None:
    video_id = reference.get("video_id")
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        return None
    thumbnails = reference.get("thumbnails")
    prefix = (f"/vi/{video_id}/", f"/vi_webp/{video_id}/")
    candidates = []
    if isinstance(thumbnails, dict):
        for name in ("maxres", "standard", "high", "medium", "default"):
            item = thumbnails.get(name)
            if isinstance(item, dict):
                candidates.append(item.get("url"))
    candidates.append(reference.get("thumbnail"))
    return next(
        (
            url
            for url in candidates
            if isinstance(url, str)
            and is_official_thumbnail_url(url)
            and urlsplit(url).path.startswith(prefix)
        ),
        None,
    )


def collect_thumbnail_benchmarks(
    research: dict,
    *,
    research_date: str,
    fetch: Callable[[str], bytes] = fetch_official_thumbnail,
) -> dict:
    """Audit the selected public sample in parallel and retain same-day measurements."""
    previous = research.get("visual_benchmarks") or {}
    cached = {}
    if previous.get("schema_version") == _SCHEMA_VERSION and previous.get("date") == research_date:
        cached = {
            (item["channel_id"], item["video_id"], item["thumbnail_url"]): item
            for item in previous.get("sample", [])
            if item.get("status") == "MEASURED"
        }
    sample: dict[str, dict] = {}
    for market, group in (
        ("BR", "brazilian_references"),
        ("INTL", "international_references"),
    ):
        for ref in research.get(group, []):
            channel_id = ref.get("channel_id")
            if not channel_id or channel_id in sample:
                continue
            sample[channel_id] = {
                "channel_id": channel_id,
                "video_id": ref.get("video_id"),
                "thumbnail_url": _thumbnail_url(ref),
                "market": market,
                "video_format": (ref.get("format_evidence") or {}).get("format"),
            }

    def measure(entry: dict) -> dict:
        key = (entry["channel_id"], entry["video_id"], entry["thumbnail_url"])
        if key in cached:
            return {**cached[key], **entry}
        url = entry["thumbnail_url"]
        if url is None:
            return {**entry, "status": "UNAVAILABLE", "reason": "official_thumbnail_url_missing"}
        try:
            metrics = map_visual_bytes(fetch(url))
        except (OSError, Image.DecompressionBombError, ValueError) as exc:
            return {**entry, "status": "UNAVAILABLE", "reason": type(exc).__name__}
        return {
            **entry,
            **metrics,
            "status": "MEASURED",
            "observed_at": datetime.now(UTC).isoformat(),
        }

    with ThreadPoolExecutor(max_workers=4) as executor:
        rows = list(executor.map(measure, sample.values()))
    return {
        "schema_version": _SCHEMA_VERSION,
        "date": research_date,
        "sample": rows,
        "channel_count": len(rows),
        "measured_count": sum(row.get("status") == "MEASURED" for row in rows),
    }


def thumbnail_comparison(benchmarks: dict, *, kind: str) -> dict:
    """Use format evidence when available and label any broader comparison."""
    measured = [row for row in benchmarks.get("sample", []) if row.get("status") == "MEASURED"]
    matching = [row for row in measured if row.get("video_format") == _FORMATS[kind]]
    rows = matching or measured
    result = {
        "scope": _FORMATS[kind] if matching else "amostra geral",
        "sample_count": len(rows),
        "sample_channels": [row["channel_id"] for row in rows],
        "median_luminance_contrast_span": None,
        "detail_column_counts": {},
        "median_dominant_color_rgb": None,
        "mobile_text_checked_count": 0,
    }
    if rows:
        metrics = [row["measured_visuals"] for row in rows]
        detail = [item["composition"]["strongest_detail_column"] for item in metrics]
        palette = [item["dominant_palette_rgb"][0] for item in metrics]
        result.update(
            median_luminance_contrast_span=median(
                item["luminance_contrast_span"] for item in metrics
            ),
            detail_column_counts=dict(Counter(column for column in detail if column)),
            median_dominant_color_rgb=[
                round(median(values)) for values in zip(*palette, strict=True)
            ],
            mobile_text_checked_count=sum(
                item["mobile_legibility"]["text"]["status"] == "OCR_CHECKED" for item in metrics
            ),
        )
    return result
