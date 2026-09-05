"""Video ranking service for optimization prioritization.

Ranks videos by opportunity score based on CTR gaps, retention gaps, view count,
and optimization history. Provides transparent scoring breakdown for each video.
"""

import statistics
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RankedVideo:
    """Ranked video with scoring breakdown."""

    video_id: str
    score: float
    breakdown: dict


def rank_videos(
    videos: list[dict],
    metrics: dict[str, dict],
    existing_changesets: set[str],
    niche_median_ctr: float,
) -> list[RankedVideo]:
    """
    Rank videos by optimization opportunity.

    Args:
        videos: List of video dicts, each with at least `video_id`, `published_at` (ISO 8601),
                and `views` (fallback when no real metrics).
        metrics: Dict mapping video_id → dict with keys: ctr (0.0-1.0), avg_view_pct (0-100),
                 impressions (int), views (int). May not contain all video_ids.
        existing_changesets: Set of video_ids that already have optimization changesets.
        niche_median_ctr: Float 0.0-1.0, median CTR for the niche.

    Returns:
        List of RankedVideo sorted by score (DESC), then by published_at (ASC) for ties.
    """
    # Step 1: Collect raw gaps and metrics flags for each video
    video_data = []

    for video in videos:
        video_id = video["video_id"]
        metrics_dict = metrics.get(video_id)

        if metrics_dict is None:
            # No real metrics: use proxy data
            ctr_gap_raw = 0.0
            retention_gap_raw = 0.0
            views_for_median = video.get("views", 0)
            metrics_flag = "PROXY_DATA_API"
        else:
            # Real metrics available
            impressions = metrics_dict.get("impressions", 0)
            ctr = metrics_dict.get("ctr", 0.0)
            avg_view_pct = metrics_dict.get("avg_view_pct", 0.0)

            ctr_gap_raw = max(0.0, niche_median_ctr - ctr) * min(1.0, impressions / 10000.0)
            retention_gap_raw = max(0.0, 0.40 - avg_view_pct / 100.0)
            views_for_median = metrics_dict.get("views", video.get("views", 0))
            metrics_flag = "REAL"

        published_at_str = video.get("published_at", "2000-01-01T00:00:00Z")
        try:
            published_at = datetime.fromisoformat(published_at_str.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            published_at = datetime.fromisoformat("2000-01-01T00:00:00+00:00")

        video_data.append(
            {
                "video_id": video_id,
                "published_at": published_at,
                "views_for_median": views_for_median,
                "ctr_gap_raw": ctr_gap_raw,
                "retention_gap_raw": retention_gap_raw,
                "metrics_flag": metrics_flag,
            }
        )

    # Step 2: Calculate median views (avoiding division by zero)
    views_list = [vd["views_for_median"] for vd in video_data]
    if views_list and any(v > 0 for v in views_list):
        median_views = statistics.median(views_list)
    else:
        median_views = 1

    # Step 3: Calculate low_views factor (already 0-1 normalized)
    for vd in video_data:
        views = vd["views_for_median"]
        if median_views == 0:
            vd["low_views"] = 0.0
        else:
            vd["low_views"] = 1.0 - min(1.0, views / median_views)

    # Step 4: Normalize ctr_gap_raw and retention_gap_raw by batch max
    max_ctr_gap = max((vd["ctr_gap_raw"] for vd in video_data), default=0.0)
    max_retention_gap = max((vd["retention_gap_raw"] for vd in video_data), default=0.0)

    for vd in video_data:
        vd["ctr_gap_normalized"] = vd["ctr_gap_raw"] / max_ctr_gap if max_ctr_gap > 0 else 0.0
        vd["retention_gap_normalized"] = (
            vd["retention_gap_raw"] / max_retention_gap if max_retention_gap > 0 else 0.0
        )

    # Step 5: Calculate score and breakdown
    ranked = []
    for vd in video_data:
        video_id = vd["video_id"]
        ctr_gap_n = vd["ctr_gap_normalized"]
        retention_gap_n = vd["retention_gap_normalized"]
        low_views = vd["low_views"]

        score = 0.5 * ctr_gap_n + 0.3 * retention_gap_n + 0.2 * low_views

        # Bonus if never optimized
        never_optimized_bonus = 0.0
        if video_id not in existing_changesets:
            score += 0.1
            never_optimized_bonus = 0.1

        breakdown = {
            "ctr_gap": ctr_gap_n,
            "retention_gap": retention_gap_n,
            "low_views": low_views,
            "never_optimized_bonus": never_optimized_bonus,
            "metrics": vd["metrics_flag"],
        }

        ranked.append(
            {
                "ranked_video": RankedVideo(video_id, score, breakdown),
                "published_at": vd["published_at"],
                "score": score,
            }
        )

    # Step 6: Sort by score (DESC), then by published_at (ASC) for ties
    ranked.sort(key=lambda x: (-x["score"], x["published_at"]))

    return [r["ranked_video"] for r in ranked]
