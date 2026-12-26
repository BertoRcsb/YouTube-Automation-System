"""Niche pattern analyzer — correlations without machine learning.

Simple, transparent analysis of snapshots (CTR, avg_view_pct) correlated with
video metadata (title length, title contains digits, duration, tags).

Minimal sample rule: if len(snapshots) < 5, return INSUFFICIENT_DATA immediately.
Otherwise, compute title-length buckets, title-has-number buckets, duration buckets,
and top tags from high-CTR videos.

Note: generated_at is deliberately None in analyze() result; the caller that persists
to disk is responsible for timestamping at save_learned_patterns() time, enabling
deterministic tests without datetime mocking.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard


def analyze(snapshots: list[dict], videos: list[dict]) -> dict:
    """Analyze niche patterns from snapshots and video metadata.

    Args:
        snapshots: List of dicts with at least video_id (str), ctr (float 0.0-1.0),
                   avg_view_pct (float 0-100).
        videos: List of dicts with at least video_id (str), title (str),
                tags (list[str]), duration_seconds (float, optional).

    Returns:
        {"status": "INSUFFICIENT_DATA" | "OK", "sample_size": int, "generated_at": None,
         "ctr_by_title_length": {...}, "ctr_by_title_has_number": {...},
         "avg_view_pct_by_duration": {...}, "top_tags": [...]}
    """
    sample_size = len(snapshots)

    # Rule: return INSUFFICIENT_DATA immediately if fewer than 5 snapshots
    if sample_size < 5:
        return {
            "status": "INSUFFICIENT_DATA",
            "sample_size": sample_size,
        }

    # Build lookup: video_id -> video metadata
    video_map = {v["video_id"]: v for v in videos}

    # Join snapshots with videos; discard snapshots without matching video
    pairs = []
    for snap in snapshots:
        vid_id = snap.get("video_id")
        video = video_map.get(vid_id)
        if video is not None:
            pairs.append((snap, video))

    # Calculate ctr_by_title_length
    ctr_by_title_length: dict[str, float | None] = {}
    title_length_buckets: dict[str, list[float]] = {"short": [], "medium": [], "long": []}

    def observed_number(value: Any) -> TypeGuard[int | float]:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    for snap, video in pairs:
        title_len = len(video.get("title", ""))
        if title_len <= 40:
            bucket = "short"
        elif title_len <= 60:
            bucket = "medium"
        else:
            bucket = "long"
        ctr = snap.get("ctr")
        if observed_number(ctr):
            title_length_buckets[bucket].append(float(ctr))

    for bucket, ctrs in title_length_buckets.items():
        if ctrs:
            ctr_by_title_length[bucket] = round(statistics.mean(ctrs), 6)

    # Calculate ctr_by_title_has_number
    ctr_by_title_has_number: dict[str, float | None] = {}
    has_number_buckets: dict[str, list[float]] = {"true": [], "false": []}

    for snap, video in pairs:
        title = video.get("title", "")
        has_digit = any(c.isdigit() for c in title)
        bucket = "true" if has_digit else "false"
        ctr = snap.get("ctr")
        if observed_number(ctr):
            has_number_buckets[bucket].append(float(ctr))

    for bucket, ctrs in has_number_buckets.items():
        if ctrs:
            ctr_by_title_has_number[bucket] = round(statistics.mean(ctrs), 6)

    # Calculate avg_view_pct_by_duration
    avg_view_pct_by_duration: dict[str, float | None] = {}
    duration_buckets: dict[str, list[float]] = {
        "under_8min": [],
        "8_to_20min": [],
        "over_20min": [],
    }

    for snap, video in pairs:
        duration = video.get("duration_seconds")
        if duration is None:
            continue  # Ignore videos without duration
        if duration < 480:
            bucket = "under_8min"
        elif duration <= 1200:
            bucket = "8_to_20min"
        else:
            bucket = "over_20min"
        avg_view_pct = snap.get("avg_view_pct")
        if observed_number(avg_view_pct):
            duration_buckets[bucket].append(float(avg_view_pct))

    for bucket, avg_view_pcts in duration_buckets.items():
        if avg_view_pcts:
            avg_view_pct_by_duration[bucket] = round(statistics.mean(avg_view_pcts), 2)

    # Calculate top_tags: find median CTR, then top 10 tags from high-CTR videos
    all_ctrs = [float(snap["ctr"]) for snap, _ in pairs if observed_number(snap.get("ctr"))]
    median_ctr = statistics.median(all_ctrs) if all_ctrs else None

    # Collect tags from videos with CTR >= median
    tag_counts: dict[str, int] = {}
    for snap, video in pairs:
        ctr = snap.get("ctr")
        if median_ctr is not None and observed_number(ctr) and ctr >= median_ctr:
            tags = video.get("tags", [])
            for tag in tags:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1

    # Sort by count (desc), then alphabetically; take top 10
    sorted_tags = sorted(
        tag_counts.items(),
        key=lambda x: (-x[1], x[0]),
    )
    top_tags = [{"tag": tag, "count": count} for tag, count in sorted_tags[:10]]

    return {
        "status": "OK",
        "sample_size": sample_size,
        "generated_at": None,
        "evidence_ids": sorted(
            {
                hashlib.sha256(
                    f"youtube-analytics:{snap.get('video_id')}:{snap.get('period_start')}:{snap.get('period_end')}".encode()
                ).hexdigest()
                for snap in snapshots
                if snap.get("video_id")
            }
        ),
        "ctr_by_title_length": ctr_by_title_length,
        "ctr_by_title_has_number": ctr_by_title_has_number,
        "avg_view_pct_by_duration": avg_view_pct_by_duration,
        "top_tags": top_tags,
    }


def save_learned_patterns(result: dict, storage_path: str = "./storage") -> None:
    """Persist analysis result to disk with current timestamp.

    Args:
        result: Dict from analyze() to be persisted.
        storage_path: Root storage directory (default "./storage").

    Fills generated_at with UTC ISO timestamp at this point (not before),
    so tests remain deterministic.
    """
    # Fill in generated_at timestamp NOW
    result_with_timestamp = result.copy()
    result_with_timestamp["generated_at"] = datetime.now(UTC).isoformat()

    # Create knowledge directory if it doesn't exist
    storage = Path(storage_path)
    knowledge_dir = storage / "knowledge"
    knowledge_dir.mkdir(parents=True, exist_ok=True)

    # Keep the legacy knowledge artifact and the named SEO/packaging ledger in
    # sync. Both contain the analyzer's established result shape; no metrics
    # are transformed or inferred here.
    output_file = knowledge_dir / "learned_patterns.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(result_with_timestamp, f, indent=2, ensure_ascii=False)

    from src.application.services.learning.ledger_store import (
        load_ledger,
        record_observation,
        save_ledger,
    )

    learning_dir = storage / "learning"
    prior = load_ledger("seo_packaging", base_dir=learning_dir)
    # Keep the established top-level shape consumed by KnowledgeBase and retain
    # the evidence observations appended by prior analyses.
    result_with_timestamp["observations"] = prior.get("observations", {})
    save_ledger("seo_packaging", result_with_timestamp, base_dir=learning_dir)
    evidence_ids = result_with_timestamp.get("evidence_ids") or []
    if evidence_ids:
        aggregate_id = hashlib.sha256(
            ("seo-packaging:" + ":".join(sorted(evidence_ids))).encode()
        ).hexdigest()
        for group in ("ctr_by_title_length", "ctr_by_title_has_number", "avg_view_pct_by_duration"):
            values = result_with_timestamp.get(group, {})
            for bucket, value in values.items():
                record_observation(
                    "seo_packaging",
                    f"{group}:{bucket}",
                    value=value,
                    source="youtube_analytics_aggregate",
                    evidence_id=f"{aggregate_id}:{group}:{bucket}",
                    observed_at=result_with_timestamp["generated_at"],
                    dimensions={
                        "bucket": bucket,
                        "sample_size": result_with_timestamp.get("sample_size"),
                        "source_evidence_ids": evidence_ids,
                    },
                    base_dir=learning_dir,
                )
