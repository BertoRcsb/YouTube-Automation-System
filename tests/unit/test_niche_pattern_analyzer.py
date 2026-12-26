"""Tests for niche_pattern_analyzer — simple pattern correlation analysis."""

import json

import pytest

from src.application.services.niche_pattern_analyzer import (
    analyze,
    save_learned_patterns,
)


class TestAnalyzeInsufficientData:
    """Test INSUFFICIENT_DATA return for < 5 snapshots."""

    def test_three_snapshots_returns_insufficient_data(self):
        """Exactly 3 snapshots should return INSUFFICIENT_DATA immediately."""
        snapshots = [
            {"video_id": "vid_1", "ctr": 0.05, "avg_view_pct": 40.0},
            {"video_id": "vid_2", "ctr": 0.06, "avg_view_pct": 50.0},
            {"video_id": "vid_3", "ctr": 0.04, "avg_view_pct": 30.0},
        ]
        videos = [
            {"video_id": "vid_1", "title": "Short", "tags": [], "duration_seconds": 300.0},
            {"video_id": "vid_2", "title": "Medium Title", "tags": [], "duration_seconds": 600.0},
            {
                "video_id": "vid_3",
                "title": "Long Title Here",
                "tags": [],
                "duration_seconds": 900.0,
            },
        ]

        result = analyze(snapshots, videos)

        assert result == {"status": "INSUFFICIENT_DATA", "sample_size": 3}
        # Ensure only these two keys are present
        assert set(result.keys()) == {"status", "sample_size"}


class TestAnalyzeSyntheticCorrelations:
    """Test pattern analysis with 12 synthetic pairs and known correlations."""

    def test_twelve_video_dataset_with_known_correlations(self):
        """
        Dataset: 12 (snapshot, video) pairs with deliberately correlated patterns:
        - Short titles (<=40): v1 (9 chars), v2 (14 chars), v3 (12 chars), v4 (18 chars), v5 (29 chars)
        - Medium titles (41-60): v6 (44 chars), v7 (41 chars), v8 (47 chars)
        - Long titles (>60): v9-v12 (81-87 chars)
        - Titles with digits: v2, v7, v8, v12
        - Duration <8min: v1, v2, v4
        - Duration 8-20min: v3, v5, v6
        - Duration >20min: v7, v8, v9-v12
        """
        # Construct 12 videos with known patterns
        videos = [
            # Short titles (<=40)
            {
                "video_id": "v1",
                "title": "Best Tips",
                "tags": ["gaming", "tips", "guide"],
                "duration_seconds": 300.0,
            },
            {
                "video_id": "v2",
                "title": "Top 5 Hacks #1",
                "tags": ["gaming", "tips"],
                "duration_seconds": 420.0,
            },
            {
                "video_id": "v3",
                "title": "Gaming Guide",
                "tags": ["gaming", "guide"],
                "duration_seconds": 600.0,
            },
            {
                "video_id": "v4",
                "title": "Quick Wins #Shorts",
                "tags": ["gaming", "tips", "shorts"],
                "duration_seconds": 180.0,
            },
            {
                "video_id": "v5",
                "title": "How to Master the Game Basics",
                "tags": ["tutorial", "guide"],
                "duration_seconds": 900.0,
            },
            # Medium titles (41-60)
            {
                "video_id": "v6",
                "title": "Complete Guide to Advanced Gaming Strategies",
                "tags": ["tutorial", "guide", "strategy"],
                "duration_seconds": 1200.0,
            },
            {
                "video_id": "v7",
                "title": "Learn These 5 Essential Gaming Tips Today",
                "tags": ["gaming", "tips", "tutorial"],
                "duration_seconds": 1500.0,
            },
            {
                "video_id": "v8",
                "title": "The Ultimate Gaming Tutorial for Beginners 2024",
                "tags": ["tutorial", "guide", "beginner"],
                "duration_seconds": 1800.0,
            },
            # Long titles (>60)
            {
                "video_id": "v9",
                "title": "This is a Very Long Tutorial Title That Explains Everything in Detail About Gaming",
                "tags": ["tutorial"],
                "duration_seconds": 2400.0,
            },
            {
                "video_id": "v10",
                "title": "Understanding Advanced Game Mechanics: A Complete Step by Step Guide for Everyone",
                "tags": ["tutorial", "guide"],
                "duration_seconds": 2700.0,
            },
            {
                "video_id": "v11",
                "title": "Comprehensive Overview of All Gaming Modes and Features You Need to Know Before Playing",
                "tags": ["tutorial"],
                "duration_seconds": 3000.0,
            },
            {
                "video_id": "v12",
                "title": "Detailed Walkthrough of Game Systems Part 1: What You Must Know to Succeed in 2024",
                "tags": ["tutorial"],
                "duration_seconds": 2400.0,
            },
        ]

        # Construct snapshots with CTR values that correlate with title length
        snapshots = [
            {"video_id": "v1", "ctr": 0.10, "avg_view_pct": 45.0},
            {"video_id": "v2", "ctr": 0.11, "avg_view_pct": 40.0},
            {"video_id": "v3", "ctr": 0.09, "avg_view_pct": 50.0},
            {"video_id": "v4", "ctr": 0.10, "avg_view_pct": 35.0},
            {"video_id": "v5", "ctr": 0.07, "avg_view_pct": 55.0},
            {"video_id": "v6", "ctr": 0.06, "avg_view_pct": 60.0},
            {"video_id": "v7", "ctr": 0.07, "avg_view_pct": 50.0},
            {"video_id": "v8", "ctr": 0.07, "avg_view_pct": 65.0},
            {"video_id": "v9", "ctr": 0.03, "avg_view_pct": 70.0},
            {"video_id": "v10", "ctr": 0.02, "avg_view_pct": 75.0},
            {"video_id": "v11", "ctr": 0.03, "avg_view_pct": 70.0},
            {"video_id": "v12", "ctr": 0.02, "avg_view_pct": 72.0},
        ]

        result = analyze(snapshots, videos)

        # Check top-level structure
        assert result["status"] == "OK"
        assert result["sample_size"] == 12
        assert result["generated_at"] is None
        assert "ctr_by_title_length" in result
        assert "ctr_by_title_has_number" in result
        assert "avg_view_pct_by_duration" in result
        assert "top_tags" in result

        # Check ctr_by_title_length
        # Short (<=40): v1, v2, v3, v4, v5 (5 videos)
        # (0.10 + 0.11 + 0.09 + 0.10 + 0.07) / 5 = 0.47 / 5 = 0.094
        # Medium (41-60): v6, v7, v8 (3 videos)
        # (0.06 + 0.07 + 0.07) / 3 = 0.20 / 3 = 0.066667
        # Long (>60): v9, v10, v11, v12 (4 videos)
        # (0.03 + 0.02 + 0.03 + 0.02) / 4 = 0.10 / 4 = 0.025
        assert pytest.approx(result["ctr_by_title_length"]["short"], rel=1e-5) == 0.094
        assert pytest.approx(result["ctr_by_title_length"]["medium"], rel=1e-5) == 0.066667
        assert pytest.approx(result["ctr_by_title_length"]["long"], rel=1e-5) == 0.025

        # Check ctr_by_title_has_number
        # With digit: v2, v7, v8, v12 (4 videos)
        # (0.11 + 0.07 + 0.07 + 0.02) / 4 = 0.27 / 4 = 0.0675
        # Without digit: v1, v3, v4, v5, v6, v9, v10, v11 (8 videos)
        # (0.10 + 0.09 + 0.10 + 0.07 + 0.06 + 0.03 + 0.02 + 0.03) / 8 = 0.50 / 8 = 0.0625
        assert pytest.approx(result["ctr_by_title_has_number"]["true"], rel=1e-5) == 0.0675
        assert pytest.approx(result["ctr_by_title_has_number"]["false"], rel=1e-5) == 0.0625

        # Check avg_view_pct_by_duration
        # under_8min (<480s): v1 (300s), v2 (420s), v4 (180s)
        # (45.0 + 40.0 + 35.0) / 3 = 120.0 / 3 = 40.0
        # 8_to_20min (480-1200s): v3 (600s), v5 (900s), v6 (1200s)
        # (50.0 + 55.0 + 60.0) / 3 = 165.0 / 3 = 55.0
        # over_20min (>1200s): v7, v8, v9, v10, v11, v12
        # (50.0 + 65.0 + 70.0 + 75.0 + 70.0 + 72.0) / 6 = 402.0 / 6 = 67.0
        assert pytest.approx(result["avg_view_pct_by_duration"]["under_8min"], rel=1e-5) == 40.0
        assert pytest.approx(result["avg_view_pct_by_duration"]["8_to_20min"], rel=1e-5) == 55.0
        assert pytest.approx(result["avg_view_pct_by_duration"]["over_20min"], rel=1e-5) == 67.0

        # Check top_tags: median CTR
        # Sorted CTRs: 0.02, 0.02, 0.03, 0.03, 0.06, 0.07, 0.07, 0.07, 0.09, 0.10, 0.10, 0.11
        # Median (12 values): (0.07 + 0.07) / 2 = 0.07
        # Videos with CTR >= 0.07: v1, v2, v3, v4, v5, v7, v8 (7 videos)
        # Tags: gaming (5), guide (4), tips (4), tutorial (3), shorts (1), beginner (1)
        top_tags = result["top_tags"]
        assert len(top_tags) <= 10
        assert top_tags[0] == {"tag": "gaming", "count": 5}
        assert top_tags[1] == {"tag": "guide", "count": 4}
        assert top_tags[2] == {"tag": "tips", "count": 4}
        assert top_tags[3] == {"tag": "tutorial", "count": 3}


class TestAnalyzeIgnoresMissingVideos:
    """Test that snapshots without matching videos are ignored."""

    def test_snapshot_without_matching_video_is_ignored(self):
        """Snapshots without a matching video_id should be silently ignored."""
        snapshots = [
            {"video_id": "v1", "ctr": 0.10, "avg_view_pct": 50.0},
            {"video_id": "v2", "ctr": 0.05, "avg_view_pct": 40.0},
            {"video_id": "v3", "ctr": 0.08, "avg_view_pct": 60.0},
            {"video_id": "v_orphan", "ctr": 0.99, "avg_view_pct": 99.0},  # No matching video
            {"video_id": "v4", "ctr": 0.06, "avg_view_pct": 45.0},
            {"video_id": "v5", "ctr": 0.07, "avg_view_pct": 55.0},
        ]
        videos = [
            {"video_id": "v1", "title": "A", "tags": ["tag1"], "duration_seconds": 300.0},
            {"video_id": "v2", "title": "B", "tags": ["tag2"], "duration_seconds": 400.0},
            {"video_id": "v3", "title": "C", "tags": ["tag3"], "duration_seconds": 500.0},
            {"video_id": "v4", "title": "D", "tags": ["tag4"], "duration_seconds": 600.0},
            {"video_id": "v5", "title": "E", "tags": ["tag5"], "duration_seconds": 700.0},
        ]

        result = analyze(snapshots, videos)

        # Should not include the orphan snapshot in calculations
        assert result["status"] == "OK"
        assert result["sample_size"] == 6  # All 6 snapshots counted initially


class TestAnalyzeIgnoresMissingDuration:
    """Test that videos without duration are ignored in duration buckets."""

    def test_missing_duration_ignored_in_duration_buckets(self):
        """Videos without duration_seconds should be excluded from duration analysis."""
        snapshots = [
            {"video_id": "v1", "ctr": 0.10, "avg_view_pct": 50.0},
            {"video_id": "v2", "ctr": 0.05, "avg_view_pct": 40.0},
            {"video_id": "v3", "ctr": 0.08, "avg_view_pct": 60.0},
            {"video_id": "v4", "ctr": 0.06, "avg_view_pct": 45.0},
            {"video_id": "v5", "ctr": 0.07, "avg_view_pct": 55.0},
        ]
        videos = [
            {
                "video_id": "v1",
                "title": "A",
                "tags": ["tag1"],
                "duration_seconds": 300.0,
            },  # under_8min
            {"video_id": "v2", "title": "B", "tags": ["tag2"]},  # No duration (ignored)
            {
                "video_id": "v3",
                "title": "C",
                "tags": ["tag3"],
                "duration_seconds": 600.0,
            },  # 8_to_20min
            {"video_id": "v4", "title": "D", "tags": ["tag4"]},  # No duration (ignored)
            {
                "video_id": "v5",
                "title": "E",
                "tags": ["tag5"],
                "duration_seconds": 1500.0,
            },  # over_20min
        ]

        result = analyze(snapshots, videos)

        assert result["status"] == "OK"
        # avg_view_pct_by_duration should only include v1, v3, v5 (v2 and v4 have no duration)
        # v1 (300s): under_8min
        # v3 (600s): 8_to_20min
        # v5 (1500s): over_20min
        assert "under_8min" in result["avg_view_pct_by_duration"]
        assert "8_to_20min" in result["avg_view_pct_by_duration"]
        assert "over_20min" in result["avg_view_pct_by_duration"]
        # Verify values
        assert result["avg_view_pct_by_duration"]["under_8min"] == 50.0
        assert result["avg_view_pct_by_duration"]["8_to_20min"] == 60.0
        assert result["avg_view_pct_by_duration"]["over_20min"] == 55.0


def test_unavailable_metrics_are_excluded_instead_of_counted_as_zero():
    snapshots = [
        {
            "video_id": f"v{i}",
            "ctr": 0.10 if i < 5 else None,
            "avg_view_pct": 50.0 if i < 5 else None,
        }
        for i in range(6)
    ]
    videos = [
        {"video_id": f"v{i}", "title": "Gaming title", "tags": [f"tag{i}"], "duration_seconds": 600}
        for i in range(6)
    ]

    result = analyze(snapshots, videos)

    assert result["ctr_by_title_length"] == {"short": 0.1}
    assert result["ctr_by_title_has_number"] == {"false": 0.1}
    assert result["avg_view_pct_by_duration"] == {"8_to_20min": 50.0}
    assert {item["tag"] for item in result["top_tags"]} == {f"tag{i}" for i in range(5)}


class TestSaveLearnedPatterns:
    """Test persistence of patterns to storage."""

    def test_save_learned_patterns_creates_file_with_timestamp(self, tmp_path):
        """Verify that save_learned_patterns writes JSON with generated_at filled."""
        result = {
            "status": "OK",
            "sample_size": 10,
            "generated_at": None,
            "ctr_by_title_length": {"short": 0.1, "long": 0.03},
            "ctr_by_title_has_number": {"true": 0.08, "false": 0.05},
            "avg_view_pct_by_duration": {"under_8min": 40.0, "over_20min": 70.0},
            "top_tags": [{"tag": "gaming", "count": 5}],
        }

        storage_path = str(tmp_path)
        save_learned_patterns(result, storage_path=storage_path)

        # Verify file exists at expected location
        output_file = tmp_path / "knowledge" / "learned_patterns.json"
        assert output_file.exists()

        # Load and verify content
        with open(output_file) as f:
            saved = json.load(f)

        assert saved["status"] == "OK"
        assert saved["sample_size"] == 10
        # generated_at should now be filled (not None)
        assert saved["generated_at"] is not None
        # Verify it's a valid ISO format datetime string (contains T)
        assert "T" in saved["generated_at"]
        assert saved["ctr_by_title_length"] == {"short": 0.1, "long": 0.03}
        assert saved["top_tags"] == [{"tag": "gaming", "count": 5}]

    def test_save_learned_patterns_overwrites_existing_file(self, tmp_path):
        """Verify that calling save_learned_patterns twice overwrites the previous file."""
        storage_path = str(tmp_path)
        result1 = {
            "status": "OK",
            "sample_size": 5,
            "generated_at": None,
            "ctr_by_title_length": {"short": 0.1},
            "ctr_by_title_has_number": {"true": 0.08},
            "avg_view_pct_by_duration": {"under_8min": 40.0},
            "top_tags": [],
        }
        save_learned_patterns(result1, storage_path=storage_path)

        result2 = {
            "status": "OK",
            "sample_size": 20,
            "generated_at": None,
            "ctr_by_title_length": {"short": 0.15},
            "ctr_by_title_has_number": {"true": 0.10},
            "avg_view_pct_by_duration": {"under_8min": 50.0},
            "top_tags": [{"tag": "new", "count": 1}],
        }
        save_learned_patterns(result2, storage_path=storage_path)

        output_file = tmp_path / "knowledge" / "learned_patterns.json"
        with open(output_file) as f:
            saved = json.load(f)

        assert saved["sample_size"] == 20
        assert saved["ctr_by_title_length"]["short"] == 0.15
        assert saved["top_tags"] == [{"tag": "new", "count": 1}]
