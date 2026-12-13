"""Collect the Shorts research snapshot without vidIQ credits.

config/knowledge/live_shorts_evidence.yaml declares a
`youtube_search_or_yt_dlp_flat_search` collector for the case where vidIQ is
unavailable, but it was never implemented, so every run had to be hand-fed
through --research. This module implements it.

It deliberately does NOT emit `kind: comparable` entries. That kind requires a
`visual_observation` field, and a scraper cannot honestly claim to have watched
anything. Entries are emitted as `search_observation`, which still carries
channel_id and therefore still backs a recurring-pattern claim across three or
more independent channels.
"""

from __future__ import annotations

import json
import statistics
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

SHORT_FORM_MAX_SECONDS = 65
DEFAULT_RESULTS_PER_QUERY = 40
MIN_CHANNELS_FOR_PATTERN = 3
VIDIQ_UNAVAILABLE_REASON = "VIDIQ_UNAVAILABLE_CREDITS"


class ResearchCollectionError(RuntimeError):
    """Raised when no usable public evidence could be collected."""


def _run_flat_search(query: str, *, limit: int, timeout: int) -> list[dict[str, Any]]:
    command = [
        "yt-dlp",
        "--flat-playlist",
        "--dump-json",
        f"ytsearch{limit}:{query}",
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ResearchCollectionError(f"yt-dlp failed for '{query}': {exc}") from exc
    rows: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def collect_research_snapshot(
    live_id: str,
    queries: Sequence[str],
    *,
    results_per_query: int = DEFAULT_RESULTS_PER_QUERY,
    timeout_seconds: int = 300,
    verified_keywords: Sequence[str] = (),
) -> dict[str, Any]:
    """Build a contract-shaped research snapshot from public search only."""
    if not queries:
        raise ResearchCollectionError("at least one query is required")
    captured_at = datetime.now(UTC).isoformat().replace("+00:00", "+00:00")

    unique: dict[str, dict[str, Any]] = {}
    for query in queries:
        for row in _run_flat_search(
            query, limit=results_per_query, timeout=timeout_seconds
        ):
            video_id = str(row.get("id") or "").strip()
            if video_id:
                unique[video_id] = row
    if not unique:
        raise ResearchCollectionError("public search returned no results")

    short_form = [
        row
        for row in unique.values()
        if (row.get("duration") or 0) and row["duration"] <= SHORT_FORM_MAX_SECONDS
    ]
    views = sorted(int(row.get("view_count") or 0) for row in short_form)
    sources: list[dict[str, Any]] = [
        {
            "id": "vidiq-market",
            "provider": "vidiq",
            "kind": "keyword_market",
            "status": "UNAVAILABLE",
            "reason": VIDIQ_UNAVAILABLE_REASON,
            "observed_at": captured_at,
            "observations": [],
            "limitations": (
                "No search volume, competition, outlier or score data. "
                "No value was invented or zero-filled."
            ),
        }
    ]

    if views:
        sources.append(
            {
                "id": "public-search-distribution",
                "provider": "youtube_public_search",
                "kind": "search_distribution",
                "status": "AVAILABLE",
                "observed_at": captured_at,
                "channel_id": "n/a",
                "observations": [
                    f"{len(unique)} unique videos returned across {len(queries)} queries.",
                    f"{len(short_form)} of them are {SHORT_FORM_MAX_SECONDS} seconds or shorter.",
                    f"Median public view count among short-form results is {int(statistics.median(views))}.",
                    f"Highest short-form result observed is {views[-1]} views.",
                ],
                "limitations": (
                    "Public search ranking is personalised and time dependent; "
                    "it provides no search volume and no proof of causation."
                ),
            }
        )

    ranked = sorted(short_form, key=lambda row: -(row.get("view_count") or 0))
    for index, row in enumerate(ranked[:8], start=1):
        channel_id = str(row.get("channel_id") or "").strip()
        if not channel_id:
            continue
        sources.append(
            {
                "id": f"search-observation-{index}",
                "provider": "youtube_public_search",
                "kind": "search_observation",
                "status": "AVAILABLE",
                "observed_at": captured_at,
                "url": f"https://www.youtube.com/watch?v={row.get('id')}",
                "video_id": row.get("id"),
                "channel_id": channel_id,
                "channel_name": row.get("channel"),
                "duration_seconds": row.get("duration"),
                "views_observed": int(row.get("view_count") or 0),
                "observations": [
                    f"Title as published: {row.get('title')}",
                    f"Public view count observed: {int(row.get('view_count') or 0)}.",
                ],
                "limitations": (
                    "Metadata only. No frame was reviewed, so no visual claim is made. "
                    "View count is descriptive and never proof of cause."
                ),
            }
        )

    observation_ids = [
        f"research:{source['id']}"
        for source in sources
        if source.get("kind") == "search_observation"
    ]
    channels = {
        source["channel_id"]
        for source in sources
        if source.get("kind") == "search_observation"
    }

    pattern_claims: list[dict[str, Any]] = []
    if len(channels) >= MIN_CHANNELS_FOR_PATTERN and views:
        pattern_claims.append(
            {
                "statement": (
                    "Short-form results for these queries cluster at a low view ceiling: "
                    f"median {int(statistics.median(views))} against a maximum of {views[-1]}."
                ),
                "evidence_ids": observation_ids,
                "independent_channels": len(channels),
                "confidence": "PUBLIC_OBSERVATION",
                "limitations": (
                    "Descriptive co-occurrence across independent channels in a search "
                    "sample, not a census, and not evidence of cause."
                ),
            }
        )

    keywords = [
        {
            "term": str(term).strip(),
            "evidence_ids": ["research:public-search-distribution"],
            "support": "Term used to retrieve the public search sample above.",
        }
        for term in verified_keywords
        if str(term).strip()
    ]

    return {
        "schema_version": 2,
        "live_id": live_id,
        "captured_at": captured_at,
        "collector": "yt_dlp_flat_search",
        "queries": list(queries),
        "sample": {
            "unique_videos_returned": len(unique),
            "short_form_videos": len(short_form),
            "distinct_channels_with_short_form": len(
                {
                    str(row.get("channel_id") or "")
                    for row in short_form
                    if row.get("channel_id")
                }
            ),
        },
        "sources": sources,
        "verified_keywords": keywords,
        "pattern_claims": pattern_claims,
        "limitations": [
            "vidIQ unavailable: no keyword volume, competition or score in this snapshot.",
            "Public view counts are descriptive observations and never causal proof.",
            "No frame of any competitor video was reviewed by this collector.",
        ],
    }
