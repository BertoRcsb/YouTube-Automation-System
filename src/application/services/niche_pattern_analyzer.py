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

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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

    for snap, video in pairs:
        title_len = len(video.get("title", ""))
        if title_len <= 40:
            bucket = "short"
        elif title_len <= 60:
            bucket = "medium"
        else:
            bucket = "long"
        title_length_buckets[bucket].append(snap.get("ctr", 0.0))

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
        has_number_buckets[bucket].append(snap.get("ctr", 0.0))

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
        duration_buckets[bucket].append(snap.get("avg_view_pct", 0.0))

    for bucket, avg_view_pcts in duration_buckets.items():
        if avg_view_pcts:
            avg_view_pct_by_duration[bucket] = round(statistics.mean(avg_view_pcts), 2)

    # Calculate top_tags: find median CTR, then top 10 tags from high-CTR videos
    all_ctrs = [snap.get("ctr", 0.0) for snap, _ in pairs]
    if not all_ctrs:
        median_ctr = 0.0
    else:
        median_ctr = statistics.median(all_ctrs)

    # Collect tags from videos with CTR >= median
    tag_counts: dict[str, int] = {}
    for snap, video in pairs:
        if snap.get("ctr", 0.0) >= median_ctr:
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
    result_with_timestamp["generated_at"] = datetime.now(timezone.utc).isoformat()

    # Create knowledge directory if it doesn't exist
    storage = Path(storage_path)
    knowledge_dir = storage / "knowledge"
    knowledge_dir.mkdir(parents=True, exist_ok=True)

    # Write to learned_patterns.json
    output_file = knowledge_dir / "learned_patterns.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(result_with_timestamp, f, indent=2)
