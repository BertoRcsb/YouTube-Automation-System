"""Unit tests for the cohort ranking (spec 017, T3.5). Pure functions, no I/O."""

from __future__ import annotations

import pytest

from src.domain.services.cohort_ranking import (
    REASON_NEW,
    REASON_REST,
    REASON_SMALL_COHORT,
    REASON_STUDIO,
    REASON_ZERO_MEDIAN,
    VideoObservation,
    rank_by_cohort,
)


def _obs(
    video_id: str,
    *,
    fmt: str = "video",
    age: int = 7,
    views: float | None = 100.0,
    minutes: float | None = 100.0,
    pct: float | None = 50.0,
    subs: float | None = 10.0,
    **extra,
) -> VideoObservation:
    return VideoObservation(
        video_id=video_id,
        format=fmt,
        age_days=age,
        views=views,
        minutes_watched=minutes,
        avg_view_percentage=pct,
        subscribers_gained=subs,
        **extra,
    )


def _by_id(ranked):
    return {video.video_id: video for video in ranked}


def test_clear_cohort_puts_worst_video_first():
    cohort = [
        _obs("a", views=10.0, minutes=10.0, pct=20.0, subs=0.0),
        _obs("b"),
        _obs("c"),
        _obs("d"),
    ]

    ranked = rank_by_cohort(cohort)

    assert ranked[0].video_id == "a"
    assert ranked[0].score > 0.0
    assert all(video.score == 0.0 for video in ranked[1:])
    assert ranked[0].cohort_size == 4
    assert all(0.0 <= video.score <= 1.0 for video in ranked)


def test_missing_metric_goes_to_missing_and_is_not_zero():
    # Medians: views 100, minutes 100, pct 50 (a is missing it), subs 10.
    cohort = [
        _obs("a", views=50.0, pct=None),
        _obs("b"),
        _obs("c"),
        _obs("d"),
    ]

    video = _by_id(rank_by_cohort(cohort))["a"]

    assert video.missing == ("avg_view_percentage",)
    # views gap 0.5 (w 0.4), minutes and subs gap 0 (w 0.3 and 0.1); pct renormalized out.
    # 0.4 * 0.5 / 0.8 = 0.25. If the missing metric counted as zero it would be 0.2.
    assert video.score == pytest.approx(0.25)


def test_small_cohort_scores_zero_with_reason():
    cohort = [_obs("a", views=1.0), _obs("b")]

    ranked = rank_by_cohort(cohort, min_cohort=3)

    for video in ranked:
        assert video.score == 0.0
        assert REASON_SMALL_COHORT in video.reasons
        assert video.cohort_size == 2


def test_rest_period_excludes_video_with_reason():
    cohort = [
        _obs("a", views=1.0, last_optimized_days_ago=10),
        _obs("b"),
        _obs("c"),
        _obs("d"),
    ]

    video = _by_id(rank_by_cohort(cohort, rest_days=28))["a"]

    assert video.score == 0.0
    assert REASON_REST in video.reasons


def test_rest_boundary_is_not_excluded():
    cohort = [_obs("a", views=1.0, last_optimized_days_ago=28), _obs("b"), _obs("c"), _obs("d")]

    video = _by_id(rank_by_cohort(cohort, rest_days=28))["a"]

    assert REASON_REST not in video.reasons
    assert video.score > 0.0


def test_new_video_excluded_with_reason():
    cohort = [
        _obs("a", views=1.0, published_days_ago=3),
        _obs("b"),
        _obs("c"),
        _obs("d"),
    ]

    video = _by_id(rank_by_cohort(cohort, min_age_days=7))["a"]

    assert video.score == 0.0
    assert REASON_NEW in video.reasons


def test_studio_experiment_excluded_with_reason():
    cohort = [
        _obs("a", views=1.0, in_studio_experiment=True),
        _obs("b"),
        _obs("c"),
        _obs("d"),
    ]

    video = _by_id(rank_by_cohort(cohort))["a"]

    assert video.score == 0.0
    assert REASON_STUDIO in video.reasons


def test_tie_order_is_stable_by_video_id():
    cohort = [_obs("c"), _obs("a"), _obs("b"), _obs("d")]

    ranked = rank_by_cohort(cohort)

    assert [video.video_id for video in ranked] == ["a", "b", "c", "d"]
    assert ranked == rank_by_cohort(list(reversed(cohort)))


def test_formats_never_mix():
    # Videos at 100 views; the short cohort sits at 1000 views. 500 is low only for shorts.
    cohort = [
        _obs("v1", fmt="video"),
        _obs("v2", fmt="video"),
        _obs("v3", fmt="video"),
        _obs("s1", fmt="short", views=1000.0),
        _obs("s2", fmt="short", views=1000.0),
        _obs("s3", fmt="short", views=500.0),
    ]

    by_id = _by_id(rank_by_cohort(cohort))

    assert by_id["v1"].score == 0.0
    assert by_id["v1"].cohort_size == 3
    assert by_id["s3"].score > 0.0
    assert by_id["s3"].cohort_size == 3
    assert by_id["s3"].format == "short"


def test_ages_never_mix():
    # At age 2 the cohort sits at 100 views; at age 7 it sits at 1000.
    cohort = [
        _obs("a2", age=2),
        _obs("b2", age=2),
        _obs("c2", age=2),
        _obs("a7", age=7, views=1000.0),
        _obs("b7", age=7, views=1000.0),
        _obs("c7", age=7, views=1000.0),
    ]

    by_id = _by_id(rank_by_cohort(cohort))

    assert by_id["a2"].score == 0.0
    assert by_id["a7"].score == 0.0
    assert by_id["a2"].cohort_size == 3
    assert by_id["a7"].cohort_size == 3


def test_zero_median_metric_is_ignored_with_reason():
    # Subscribers median is 0: the metric is ignored, not counted as missing.
    cohort = [
        _obs("a", views=50.0, subs=0.0),
        _obs("b", subs=0.0),
        _obs("c", subs=0.0),
        _obs("d", subs=0.0),
    ]

    video = _by_id(rank_by_cohort(cohort))["a"]

    assert "subscribers_gained" not in video.missing
    assert any(REASON_ZERO_MEDIAN in reason for reason in video.reasons)
    # views gap 0.5 (w 0.4); minutes and pct gap 0; subs ignored: 0.4 * 0.5 / 0.9 = 0.2222.
    assert video.score == pytest.approx(0.2 / 0.9)
