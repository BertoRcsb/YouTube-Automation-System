"""Tests for the --learn wiring in growth_commands.py and the TitleScorer
learned_patterns prior (Phase 7).

The collect-metrics command itself needs a live DB session end-to-end, which is
outside this phase's file ownership (no persistence/test-fixture files were touched).
Instead we unit-test the specific small pieces added: `build_learn_snapshots`
(pure, no DB) and `TitleScorer`'s bounded learned_patterns prior.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.niche_pattern_analyzer import save_learned_patterns
from src.application.services.title_scorer import TitleScorer
from src.interfaces.cli.growth_commands import build_learn_snapshots

pytestmark = pytest.mark.unit


class TestBuildLearnSnapshots:
    def test_no_snapshots_detail_returns_empty(self):
        result = {"videos": 1, "snapshots": 1, "failures": []}
        assert build_learn_snapshots(result, ["vid1"]) == []

    def test_returns_snapshots_detail_when_present(self):
        snaps = [{"video_id": "vid1", "ctr": 0.05, "avg_view_pct": 40.0}]
        result = {"videos": 1, "snapshots": 1, "failures": [], "snapshots_detail": snaps}
        assert build_learn_snapshots(result, ["vid1"]) == snaps

    def test_merges_only_persisted_rows_for_same_period(self, tmp_path):
        path = tmp_path / "analytics" / "vid2" / "snapshots.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "video_id": "vid2",
                    "period_start": "2026-01-01",
                    "period_end": "2026-01-28",
                    "collected_at": "2026-01-29T00:00:00+00:00",
                    "ctr": 0.04,
                    "avg_view_pct": 30,
                }
            )
            + "\n"
            + json.dumps(
                {
                    "video_id": "vid3",
                    "period_start": "2025-12-01",
                    "period_end": "2025-12-28",
                    "collected_at": "2025-12-29T00:00:00+00:00",
                    "ctr": 0.99,
                    "avg_view_pct": 99,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        current = {
            "snapshots_detail": [
                {
                    "video_id": "vid1",
                    "period_start": "2026-01-01",
                    "period_end": "2026-01-28",
                    "collected_at": datetime.now(UTC),
                    "ctr": 0.05,
                    "avg_view_pct": 40,
                }
            ]
        }

        rows = build_learn_snapshots(current, ["vid2"], str(tmp_path))

        assert {row["video_id"] for row in rows} == {"vid1", "vid2"}


def test_learned_patterns_persist_to_seo_ledger_and_are_retrieved(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    result = {
        "status": "OK",
        "sample_size": 5,
        "ctr_by_title_length": {"short": 0.07, "medium": 0.03},
        "ctr_by_title_has_number": {},
        "avg_view_pct_by_duration": {},
        "top_tags": [],
    }

    save_learned_patterns(result, storage_path=str(tmp_path))

    assert KnowledgeBase.load().learned_patterns["sample_size"] == 5
    persisted = json.loads((tmp_path / "learning" / "seo_packaging.json").read_text())
    assert persisted["ctr_by_title_length"] == result["ctr_by_title_length"]


class TestTitleScorerLearnedPatternsPrior:
    def test_none_learned_patterns_identical_to_omitted(self):
        scorer = TitleScorer()
        titles = ["Arma 3 Gameplay!", "Top 10 Best Moments (2024)", "x"]
        for title in titles:
            with_none = scorer.score_title_candidate(title, learned_patterns=None)
            without_param = scorer.score_title_candidate(title)
            assert with_none == without_param

    def test_empty_dict_is_noop(self):
        scorer = TitleScorer()
        title = "Arma 3 Gameplay: Tactical Shooter [PS5]"
        baseline = scorer.score_title_candidate(title)
        with_empty = scorer.score_title_candidate(title, learned_patterns={})
        assert baseline == with_empty

    def test_learned_patterns_bounded_adjustment(self):
        scorer = TitleScorer()
        title = "Short Title"  # length <= 40 -> "short" bucket, no digits -> "false" bucket

        baseline = scorer.score_title_candidate(title)

        learned_patterns = {
            "status": "OK",
            "sample_size": 10,
            "generated_at": "2024-01-01T00:00:00+00:00",
            "ctr_by_title_length": {"short": 0.08, "medium": 0.04, "long": 0.02},
            "ctr_by_title_has_number": {"true": 0.03, "false": 0.07},
            "avg_view_pct_by_duration": {},
            "top_tags": [],
        }

        adjusted = scorer.score_title_candidate(title, learned_patterns=learned_patterns)

        diff = adjusted["TITLE_SCORE"] - baseline["TITLE_SCORE"]
        assert -5 <= diff <= 5
        assert 0 <= adjusted["TITLE_SCORE"] <= 100

    def test_insufficient_data_status_is_noop(self):
        scorer = TitleScorer()
        title = "Arma 3 Gameplay!"
        baseline = scorer.score_title_candidate(title)
        adjusted = scorer.score_title_candidate(
            title, learned_patterns={"status": "INSUFFICIENT_DATA", "sample_size": 2}
        )
        assert baseline == adjusted

    def test_never_exceeds_bounds_for_extreme_title(self):
        scorer = TitleScorer()
        title = "A" * 5  # very short, no digits
        learned_patterns = {
            "status": "OK",
            "ctr_by_title_length": {"short": 0.99, "medium": 0.0, "long": 0.0},
            "ctr_by_title_has_number": {"true": 0.0, "false": 0.99},
        }
        result = scorer.score_title_candidate(title, learned_patterns=learned_patterns)
        assert 0 <= result["TITLE_SCORE"] <= 100
