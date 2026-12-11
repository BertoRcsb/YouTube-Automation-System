"""Tests for SEO packaging experiments (open, wait, close, verdicts, pattern eligibility)."""

from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.learning.experiments import (
    close_experiment,
    due_experiments,
    experiments_for,
    open_experiment,
)
from src.application.services.learning.ledger_store import load_ledger

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
BASE = {
    "views": 100.0,
    "minutes_watched": 500.0,
    "avg_view_percentage": 40.0,
    "subscribers_gained": 10.0,
}
SAME = {
    "views": 100.0,
    "minutes_watched": 500.0,
    "avg_view_percentage": 40.0,
    "subscribers_gained": 10.0,
}


def _open(
    base,
    *,
    video_id="vid1",
    kind="title",
    applied_at=T0,
    pattern_id="p1",
    baseline=None,
    control_before=None,
    window_days=7,
):
    return open_experiment(
        base,
        video_id=video_id,
        kind=kind,
        before_sha256="a" * 64,
        after_sha256="b" * 64,
        applied_at=applied_at,
        pattern_id=pattern_id,
        baseline=dict(BASE if baseline is None else baseline),
        control_before=control_before,
        window_days=window_days,
    )


def _after(views=100.0, minutes=500.0, avg=40.0, subs=10.0):
    return {
        "views": views,
        "minutes_watched": minutes,
        "avg_view_percentage": avg,
        "subscribers_gained": subs,
    }


class TestOpenExperiment:
    def test_open_records_open_observation_with_dimensions(self, tmp_path):
        key = _open(tmp_path, kind="title", pattern_id="p-x")

        assert key == "vid1:experiment:1"
        record = load_ledger("seo_packaging", base_dir=tmp_path)[key]
        observation = record["observations"][0]
        assert observation["source"] == "experiment"
        assert observation["evidence_id"] == "vid1:experiment:1:open"
        assert observation["value"] is None
        dims = observation["dimensions"]
        assert dims["kind"] == "title"
        assert dims["before_sha256"] == "a" * 64
        assert dims["after_sha256"] == "b" * 64
        assert dims["applied_at"] == T0.isoformat()
        assert dims["pattern_id"] == "p-x"
        assert dims["baseline"] == BASE
        assert dims["control_before"] is None
        assert dims["window_days"] == 7
        assert dims["status"] == "OPEN"

    def test_numbering_is_sequential_per_video(self, tmp_path):
        first = _open(tmp_path, kind="description", applied_at=T0)
        second = _open(tmp_path, kind="tags", applied_at=T0 + timedelta(days=29))
        other_video = _open(tmp_path, video_id="vid2", kind="tags", applied_at=T0)

        assert first == "vid1:experiment:1"
        assert second == "vid1:experiment:2"
        assert other_video == "vid2:experiment:1"

    def test_second_title_experiment_for_same_video_is_refused(self, tmp_path):
        _open(tmp_path, kind="title", applied_at=T0)

        with pytest.raises(ValueError, match="title"):
            _open(tmp_path, kind="title", applied_at=T0 + timedelta(days=60))

    def test_rest_period_refuses_experiment_within_28_days(self, tmp_path):
        _open(tmp_path, kind="tags", applied_at=T0)

        with pytest.raises(ValueError, match="28 days"):
            _open(tmp_path, kind="description", applied_at=T0 + timedelta(days=10))

    def test_rest_period_allows_experiment_at_28_days(self, tmp_path):
        _open(tmp_path, kind="tags", applied_at=T0)

        key = _open(tmp_path, kind="description", applied_at=T0 + timedelta(days=28))

        assert key == "vid1:experiment:2"

    def test_rest_period_does_not_block_other_videos(self, tmp_path):
        _open(tmp_path, video_id="vid1", kind="tags", applied_at=T0)

        assert _open(tmp_path, video_id="vid2", kind="tags", applied_at=T0) == "vid2:experiment:1"

    def test_invalid_kind_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="kind"):
            _open(tmp_path, kind="thumbnail")

    def test_naive_applied_at_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="timezone-aware"):
            _open(tmp_path, applied_at=datetime(2026, 12, 1, 12, 0))


class TestDueExperiments:
    def test_not_due_before_window_ends(self, tmp_path):
        _open(tmp_path, window_days=7)

        assert due_experiments(tmp_path, T0 + timedelta(days=6)) == []

    def test_due_when_window_ends(self, tmp_path):
        key = _open(tmp_path, window_days=7)

        due = due_experiments(tmp_path, T0 + timedelta(days=7))

        assert [item["key"] for item in due] == [key]
        assert due[0]["status"] == "OPEN"

    def test_closed_experiment_is_not_due(self, tmp_path):
        key = _open(tmp_path, window_days=2)
        close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=3))

        assert due_experiments(tmp_path, T0 + timedelta(days=30)) == []


class TestCloseExperiment:
    def test_promote_when_views_improve_ten_percent(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(
            tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7)
        )

        assert result["verdict"] == "promote"
        assert result["ratios"]["views"] == pytest.approx(1.15)
        assert result["improvement"]["views"] == pytest.approx(0.15)
        assert result["missing"] == []
        assert result["is_rule"] is False
        assert result["n"] == 1
        assert result["eligible_for_pattern"] is False
        assert result["closed_at"] == (T0 + timedelta(days=7)).isoformat()

    def test_result_is_recorded_as_experiment_result_observation(self, tmp_path):
        key = _open(tmp_path)
        close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7))

        observations = load_ledger("seo_packaging", base_dir=tmp_path)[key]["observations"]
        result_observation = next(o for o in observations if o["source"] == "experiment_result")
        assert result_observation["evidence_id"] == f"{key}:result"
        assert result_observation["value"] == pytest.approx(1.15)
        assert result_observation["dimensions"]["verdict"] == "promote"

    def test_rollback_when_a_metric_drops_six_percent(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(
            tmp_path, key, after=_after(views=94.0), now=T0 + timedelta(days=7)
        )

        assert result["verdict"] == "rollback"
        assert result["ratios"]["views"] == pytest.approx(0.94)
        assert result["eligible_for_pattern"] is False

    def test_rollback_when_secondary_metric_drops_beyond_tolerance(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(
            tmp_path, key, after=_after(views=130.0, minutes=460.0), now=T0 + timedelta(days=7)
        )

        assert result["verdict"] == "rollback"

    def test_keep_observing_for_small_gain(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(
            tmp_path, key, after=_after(views=105.0), now=T0 + timedelta(days=7)
        )

        assert result["verdict"] == "keep_observing"
        assert result["is_rule"] is False

    def test_missing_metric_is_listed_and_never_zero(self, tmp_path):
        key = _open(tmp_path, baseline={**BASE, "minutes_watched": 0.0})

        result = close_experiment(
            tmp_path,
            key,
            after={"views": 115.0, "minutes_watched": 300.0, "avg_view_percentage": None},
            now=T0 + timedelta(days=7),
        )

        assert "subscribers_gained" in result["missing"]
        assert "avg_view_percentage" in result["missing"]
        assert "minutes_watched" in result["missing"]
        assert "subscribers_gained" not in result["ratios"]
        assert "avg_view_percentage" not in result["ratios"]
        assert "minutes_watched" not in result["ratios"]
        assert result["verdict"] == "promote"

    def test_inconclusive_when_no_metric_is_comparable(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(tmp_path, key, after={}, now=T0 + timedelta(days=7))

        assert result["verdict"] == "inconclusive"
        assert result["ratios"] == {}
        assert sorted(result["missing"]) == sorted(BASE)

    def test_control_normalizes_channel_wide_growth(self, tmp_path):
        control_before = {
            "views": 1000.0,
            "minutes_watched": 5000.0,
            "avg_view_percentage": 40.0,
            "subscribers_gained": 100.0,
        }
        control_after = {
            "views": 1200.0,
            "minutes_watched": 6000.0,
            "avg_view_percentage": 40.0,
            "subscribers_gained": 120.0,
        }
        key = _open(tmp_path, control_before=control_before)

        result = close_experiment(
            tmp_path,
            key,
            after=_after(views=120.0, minutes=600.0, avg=40.0, subs=12.0),
            control_after=control_after,
            now=T0 + timedelta(days=7),
        )

        assert result["control_used"] is True
        assert result["ratios"]["views"] == pytest.approx(1.0)
        assert result["verdict"] == "keep_observing"

    def test_control_still_promotes_real_gain_above_channel(self, tmp_path):
        control_before = {
            "views": 1000.0,
            "minutes_watched": 5000.0,
            "avg_view_percentage": 40.0,
            "subscribers_gained": 100.0,
        }
        control_after = {
            "views": 1200.0,
            "minutes_watched": 6000.0,
            "avg_view_percentage": 40.0,
            "subscribers_gained": 120.0,
        }
        key = _open(tmp_path, control_before=control_before)

        result = close_experiment(
            tmp_path,
            key,
            after=_after(views=140.0, minutes=600.0, avg=40.0, subs=12.0),
            control_after=control_after,
            now=T0 + timedelta(days=7),
        )

        assert result["verdict"] == "promote"

    def test_control_missing_at_close_makes_metrics_missing(self, tmp_path):
        control_before = {
            "views": 1000.0,
            "minutes_watched": 5000.0,
            "avg_view_percentage": 40.0,
            "subscribers_gained": 100.0,
        }
        key = _open(tmp_path, control_before=control_before)

        result = close_experiment(
            tmp_path, key, after=_after(views=140.0), now=T0 + timedelta(days=7)
        )

        assert result["ratios"] == {}
        assert result["verdict"] == "inconclusive"

    def test_closing_twice_raises(self, tmp_path):
        key = _open(tmp_path)
        close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7))

        with pytest.raises(ValueError, match="already closed"):
            close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=8))

    def test_closing_unknown_key_raises(self, tmp_path):
        with pytest.raises(ValueError, match="unknown experiment"):
            close_experiment(tmp_path, "vid9:experiment:1", after=_after(), now=T0)

    def test_eligible_for_pattern_only_on_third_promotion(self, tmp_path):
        results = []
        for video_id in ("v1", "v2", "v3"):
            key = _open(tmp_path, video_id=video_id, pattern_id="pattern-x")
            results.append(
                close_experiment(
                    tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7)
                )
            )

        assert [r["verdict"] for r in results] == ["promote", "promote", "promote"]
        assert [r["eligible_for_pattern"] for r in results] == [False, False, True]
        assert all(r["is_rule"] is False for r in results)

    def test_other_pattern_promotions_do_not_count(self, tmp_path):
        for video_id in ("v1", "v2"):
            key = _open(tmp_path, video_id=video_id, pattern_id="pattern-x")
            close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7))
        key = _open(tmp_path, video_id="v3", pattern_id="pattern-y")

        result = close_experiment(
            tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7)
        )

        assert result["eligible_for_pattern"] is False


class TestExperimentsFor:
    def test_returns_only_that_video_in_order(self, tmp_path):
        _open(tmp_path, video_id="vid1", kind="description", applied_at=T0)
        _open(tmp_path, video_id="vid1", kind="tags", applied_at=T0 + timedelta(days=30))
        _open(tmp_path, video_id="vid2", kind="tags", applied_at=T0)

        items = experiments_for(tmp_path, "vid1")

        assert [item["key"] for item in items] == ["vid1:experiment:1", "vid1:experiment:2"]
        assert [item["status"] for item in items] == ["OPEN", "OPEN"]

    def test_status_becomes_closed_after_result(self, tmp_path):
        key = _open(tmp_path)
        close_experiment(tmp_path, key, after=_after(views=115.0), now=T0 + timedelta(days=7))

        items = experiments_for(tmp_path, "vid1")

        assert items[0]["status"] == "CLOSED"
        assert items[0]["result"]["verdict"] == "promote"


class TestWindow14AndSampleVerdict:
    def test_window_14_is_valid_and_7_stays_valid(self, tmp_path):
        assert _open(tmp_path, window_days=14) == "vid1:experiment:1"

    def test_window_3_is_still_refused(self, tmp_path):
        with pytest.raises(ValueError, match="window_days"):
            _open(tmp_path, window_days=3)

    def test_sem_amostra_is_never_promote_nor_rollback_nor_pattern(self, tmp_path):
        key = _open(tmp_path, pattern_id="p-x")

        # Queda forte nas views: sem amostra, o veredito é sem_amostra, não rollback.
        result = close_experiment(
            tmp_path,
            key,
            after=_after(views=0.0),
            now=T0 + timedelta(days=28),
            sem_amostra=True,
        )

        assert result["verdict"] == "sem_amostra"
        assert result["reason"] == "AMOSTRA_INSUFICIENTE"
        assert result["eligible_for_pattern"] is False
        assert result["after"]["views"] == 0.0
        assert result["is_rule"] is False

    def test_default_close_keeps_old_verdict(self, tmp_path):
        key = _open(tmp_path)

        result = close_experiment(
            tmp_path, key, after=_after(views=130.0, minutes=650.0), now=T0 + timedelta(days=7)
        )

        assert result["verdict"] == "promote"
