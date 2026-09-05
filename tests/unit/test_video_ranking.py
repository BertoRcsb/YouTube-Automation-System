"""Unit tests for video ranking service with transparent scoring breakdown."""

import pytest

from src.domain.services.video_ranking import RankedVideo, rank_videos


def test_rank_videos_comprehensive_scoring():
    """
    Test video ranking with 5 carefully designed videos.

    Setup:
    - niche_median_ctr = 0.05
    - Videos with fixed values, hand-calculated expected scores

    Video 1 (v1): Published 2024-01-01, real metrics, CTR below median (SHOULD RANK HIGH)
    - ctr=0.02 (below 0.05 median)
    - avg_view_pct=30 (below 40%)
    - impressions=20000
    - views=500
    - In existing_changesets (already has changeset)

    Calculation v1:
    - ctr_gap_raw = max(0, 0.05-0.02) * min(1.0, 20000/10000) = 0.03 * 1.0 = 0.03
    - retention_gap_raw = max(0, 0.40-30/100) = 0.10
    - low_views_component: views/median = 500/400 = 1.25 → clipped to 1.0 → low_views = 0.0

    Video 2 (v2): Published 2024-02-01, real metrics, CTR above median
    - ctr=0.08 (above 0.05 median, so ctr_gap=0)
    - avg_view_pct=25 (below 40%)
    - impressions=15000
    - views=600
    - NOT in existing_changesets

    Calculation v2:
    - ctr_gap_raw = max(0, 0.05-0.08) * ... = 0.0
    - retention_gap_raw = max(0, 0.40-25/100) = 0.15
    - low_views = 1.0 - min(1.0, 600/400) = 0.0

    Video 3 (v3): Published 2024-03-01, NO metrics (PROXY)
    - Only views=300 (fallback, no real metrics)
    - NOT in existing_changesets

    Calculation v3:
    - ctr_gap_raw = 0.0 (no metrics)
    - retention_gap_raw = 0.0 (no metrics)
    - low_views = 1.0 - min(1.0, 300/400) = 1.0 - 0.75 = 0.25
    - metrics flag = "PROXY_DATA_API"

    Video 4 (v4): Published 2024-04-01, real metrics, CTR equal to median
    - ctr=0.05 (equal to median)
    - avg_view_pct=38 (close to 40%)
    - impressions=10000
    - views=400
    - NOT in existing_changesets

    Calculation v4:
    - ctr_gap_raw = max(0, 0.05-0.05) * min(1.0, 10000/10000) = 0.0
    - retention_gap_raw = max(0, 0.40-38/100) = 0.02
    - low_views = 1.0 - min(1.0, 400/400) = 0.0

    Video 5 (v5): Published 2024-01-15 (EARLIER than v4/v1 for tiebreak), same metrics as v4
    - Designed to have EXACTLY same score as v4 for tiebreak testing
    - ctr=0.05, avg_view_pct=38, impressions=10000, views=400
    - NOT in existing_changesets

    Calculation v5:
    - Same as v4: ctr_gap_raw=0, retention_gap_raw=0.02, low_views=0.0

    Median views: [500, 600, 300, 400, 400] → sorted [300, 400, 400, 500, 600] → median=400

    Batch normalization:
    - max_ctr_gap = max(0.03, 0, 0, 0, 0) = 0.03
    - max_retention_gap = max(0.10, 0.15, 0, 0.02, 0.02) = 0.15

    Final normalized gaps:
    - v1: ctr_gap_n = 0.03/0.03 = 1.0, retention_gap_n = 0.10/0.15 ≈ 0.6667
    - v2: ctr_gap_n = 0/0.03 = 0.0, retention_gap_n = 0.15/0.15 = 1.0
    - v3: ctr_gap_n = 0/0.03 = 0.0, retention_gap_n = 0/0.15 = 0.0
    - v4: ctr_gap_n = 0/0.03 = 0.0, retention_gap_n = 0.02/0.15 ≈ 0.1333
    - v5: ctr_gap_n = 0/0.03 = 0.0, retention_gap_n = 0.02/0.15 ≈ 0.1333

    Scores (0.5*ctr_gap + 0.3*retention_gap + 0.2*low_views + bonus):
    - v1: 0.5*1.0 + 0.3*0.6667 + 0.2*0.0 = 0.5 + 0.2 + 0 = 0.7 (NO bonus: in existing_changesets)
    - v2: 0.5*0.0 + 0.3*1.0 + 0.2*0.0 + 0.1 = 0.3 + 0.1 = 0.4
    - v3: 0.5*0.0 + 0.3*0.0 + 0.2*0.25 + 0.1 = 0.05 + 0.1 = 0.15
    - v4: 0.5*0.0 + 0.3*0.1333 + 0.2*0.0 + 0.1 ≈ 0.04 + 0.1 = 0.14
    - v5: 0.5*0.0 + 0.3*0.1333 + 0.2*0.0 + 0.1 ≈ 0.04 + 0.1 = 0.14

    Expected order: v1 (0.7), v2 (0.4), v3 (0.15), v5 (0.14 + 2024-01-15), v4 (0.14 + 2024-04-01)
    (v5 comes before v4 because same score but earlier published_at)
    """
    videos = [
        {"video_id": "v1", "published_at": "2024-01-01T00:00:00Z", "views": 500},
        {"video_id": "v2", "published_at": "2024-02-01T00:00:00Z", "views": 600},
        {"video_id": "v3", "published_at": "2024-03-01T00:00:00Z", "views": 300},
        {"video_id": "v4", "published_at": "2024-04-01T00:00:00Z", "views": 400},
        {"video_id": "v5", "published_at": "2024-01-15T00:00:00Z", "views": 400},
    ]

    metrics = {
        "v1": {
            "ctr": 0.02,
            "avg_view_pct": 30.0,
            "impressions": 20000,
            "views": 500,
        },
        "v2": {
            "ctr": 0.08,
            "avg_view_pct": 25.0,
            "impressions": 15000,
            "views": 600,
        },
        # v3 has NO metrics entry (PROXY_DATA_API case)
        "v4": {
            "ctr": 0.05,
            "avg_view_pct": 38.0,
            "impressions": 10000,
            "views": 400,
        },
        "v5": {
            "ctr": 0.05,
            "avg_view_pct": 38.0,
            "impressions": 10000,
            "views": 400,
        },
    }

    existing_changesets = {"v1"}  # Only v1 already has a changeset
    niche_median_ctr = 0.05

    result = rank_videos(videos, metrics, existing_changesets, niche_median_ctr)

    # Verify result structure
    assert len(result) == 5
    assert all(isinstance(r, RankedVideo) for r in result)

    # Expected order: v1 (0.7), v2 (0.4), v3 (0.15), v5 (0.14 early), v4 (0.14 late)
    assert result[0].video_id == "v1"
    assert result[1].video_id == "v2"
    assert result[2].video_id == "v3"
    assert result[3].video_id == "v5"
    assert result[4].video_id == "v4"

    # v1: high CTR gap below median, high retention gap, no views gap
    # Score = 0.5*1.0 + 0.3*(0.10/0.15) + 0.2*0.0 = 0.7
    assert result[0].score == pytest.approx(0.7, abs=0.01)
    assert result[0].breakdown["ctr_gap"] == pytest.approx(1.0, abs=0.01)
    assert result[0].breakdown["retention_gap"] == pytest.approx(0.6667, abs=0.01)
    assert result[0].breakdown["low_views"] == pytest.approx(0.0, abs=0.01)
    assert result[0].breakdown["never_optimized_bonus"] == 0.0  # IN existing_changesets
    assert result[0].breakdown["metrics"] == "REAL"

    # v2: no CTR gap (above median), high retention gap, no views gap
    # Score = 0.5*0.0 + 0.3*1.0 + 0.2*0.0 + 0.1 = 0.4
    assert result[1].score == pytest.approx(0.4, abs=0.01)
    assert result[1].breakdown["ctr_gap"] == pytest.approx(0.0, abs=0.01)
    assert result[1].breakdown["retention_gap"] == pytest.approx(1.0, abs=0.01)
    assert result[1].breakdown["low_views"] == pytest.approx(0.0, abs=0.01)
    assert result[1].breakdown["never_optimized_bonus"] == 0.1  # NOT in existing_changesets
    assert result[1].breakdown["metrics"] == "REAL"

    # v3: proxy (no metrics), low views
    # Score = 0.5*0.0 + 0.3*0.0 + 0.2*0.25 + 0.1 = 0.15
    assert result[2].score == pytest.approx(0.15, abs=0.01)
    assert result[2].breakdown["ctr_gap"] == pytest.approx(0.0, abs=0.01)
    assert result[2].breakdown["retention_gap"] == pytest.approx(0.0, abs=0.01)
    assert result[2].breakdown["low_views"] == pytest.approx(0.25, abs=0.01)
    assert result[2].breakdown["never_optimized_bonus"] == 0.1
    assert result[2].breakdown["metrics"] == "PROXY_DATA_API"

    # v5 and v4: tied score ~0.14, but v5 published earlier (2024-01-15 vs 2024-04-01)
    # So v5 comes first
    # Score = 0.5*0.0 + 0.3*(0.02/0.15) + 0.2*0.0 + 0.1 ≈ 0.14
    assert result[3].score == pytest.approx(0.14, abs=0.01)
    assert result[3].video_id == "v5"  # Earlier published_at wins in tiebreak
    assert result[3].breakdown["never_optimized_bonus"] == 0.1

    assert result[4].score == pytest.approx(0.14, abs=0.01)
    assert result[4].video_id == "v4"
    assert result[4].breakdown["never_optimized_bonus"] == 0.1


def test_rank_videos_empty_list():
    """Empty video list returns empty result."""
    result = rank_videos([], {}, set(), 0.05)
    assert result == []


def test_rank_videos_single_video():
    """Single video is ranked correctly."""
    videos = [{"video_id": "solo", "published_at": "2024-01-01T00:00:00Z", "views": 100}]
    metrics = {"solo": {"ctr": 0.03, "avg_view_pct": 35.0, "impressions": 5000, "views": 100}}
    result = rank_videos(videos, metrics, set(), 0.05)

    assert len(result) == 1
    assert result[0].video_id == "solo"
    assert result[0].breakdown["metrics"] == "REAL"
    # ctr_gap_raw = max(0, 0.05-0.03)*min(1.0, 5000/10000) = 0.02*0.5 = 0.01
    # retention_gap_raw = max(0, 0.40-0.35) = 0.05
    # median_views = 100, low_views = 1.0 - min(1.0, 100/100) = 0.0
    # max_ctr_gap = 0.01, max_retention_gap = 0.05
    # ctr_gap_n = 0.01/0.01 = 1.0, retention_gap_n = 0.05/0.05 = 1.0
    # score = 0.5*1.0 + 0.3*1.0 + 0.2*0.0 + 0.1 = 0.9
    assert result[0].score == pytest.approx(0.9, abs=0.01)


def test_rank_videos_all_proxy_data():
    """All videos without metrics use proxy data path."""
    videos = [
        {"video_id": "p1", "published_at": "2024-01-01T00:00:00Z", "views": 100},
        {"video_id": "p2", "published_at": "2024-01-02T00:00:00Z", "views": 200},
    ]
    metrics = {}  # No real metrics for any video

    result = rank_videos(videos, metrics, set(), 0.05)

    assert len(result) == 2
    assert result[0].breakdown["metrics"] == "PROXY_DATA_API"
    assert result[1].breakdown["metrics"] == "PROXY_DATA_API"
    # Both should have zero gaps (no real metrics)
    assert result[0].breakdown["ctr_gap"] == 0.0
    assert result[0].breakdown["retention_gap"] == 0.0


def test_rank_videos_handles_zero_median_views():
    """When all videos have zero views, median is set to 1 to avoid division by zero."""
    videos = [
        {"video_id": "z1", "published_at": "2024-01-01T00:00:00Z", "views": 0},
        {"video_id": "z2", "published_at": "2024-01-02T00:00:00Z", "views": 0},
    ]
    metrics = {
        "z1": {"ctr": 0.03, "avg_view_pct": 30.0, "impressions": 1000, "views": 0},
        "z2": {"ctr": 0.04, "avg_view_pct": 35.0, "impressions": 1000, "views": 0},
    }

    result = rank_videos(videos, metrics, set(), 0.05)

    # Should not crash; low_views should handle zero views gracefully
    assert len(result) == 2
    # With median_views=1 and all views=0: low_views = 1.0 - min(1.0, 0/1) = 1.0
    for r in result:
        assert r.breakdown["low_views"] == pytest.approx(1.0, abs=0.01)


def test_rank_videos_bonus_applied_only_when_needed():
    """Videos in existing_changesets get no bonus; others get +0.1."""
    videos = [
        {"video_id": "new", "published_at": "2024-01-01T00:00:00Z", "views": 100},
        {"video_id": "old", "published_at": "2024-01-02T00:00:00Z", "views": 100},
    ]
    metrics = {}
    existing_changesets = {"old"}

    result = rank_videos(videos, metrics, existing_changesets, 0.05)

    # "new" should rank higher due to bonus
    assert result[0].video_id == "new"
    assert result[0].breakdown["never_optimized_bonus"] == 0.1
    assert result[1].video_id == "old"
    assert result[1].breakdown["never_optimized_bonus"] == 0.0


def test_rank_videos_published_at_iso8601_parsing():
    """published_at is correctly parsed from ISO 8601 format."""
    videos = [
        {"video_id": "v1", "published_at": "2024-01-01T12:30:45Z", "views": 100},
        {"video_id": "v2", "published_at": "2024-01-01T12:30:44Z", "views": 100},  # 1 sec earlier
    ]
    metrics = {}

    result = rank_videos(videos, metrics, set(), 0.05)

    # v2 published 1 second earlier, so should come first if scores are tied
    assert result[0].video_id == "v2"
    assert result[1].video_id == "v1"


def test_rank_videos_max_zero_normalization():
    """When max gap is zero, all normalized gaps should be zero (no division by zero)."""
    videos = [
        {"video_id": "flat1", "published_at": "2024-01-01T00:00:00Z", "views": 100},
        {"video_id": "flat2", "published_at": "2024-01-02T00:00:00Z", "views": 100},
    ]
    metrics = {
        "flat1": {"ctr": 0.05, "avg_view_pct": 40.0, "impressions": 1000, "views": 100},
        "flat2": {"ctr": 0.05, "avg_view_pct": 40.0, "impressions": 1000, "views": 100},
    }

    result = rank_videos(videos, metrics, set(), 0.05)

    # Both should have gaps of 0
    assert result[0].breakdown["ctr_gap"] == 0.0
    assert result[0].breakdown["retention_gap"] == 0.0
    assert result[1].breakdown["ctr_gap"] == 0.0
    assert result[1].breakdown["retention_gap"] == 0.0
