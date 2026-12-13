"""Tests for ledger_store persistence and promotion decision recording."""
import json
from pathlib import Path

import pytest

from src.application.services.learning.ledgers import LEDGER_NAMES, PromotionDecision
from src.application.services.learning.ledger_store import (
    ensure_all_ledgers_exist,
    ledger_path,
    load_ledger,
    record_candidate_result,
    save_ledger,
    record_observation,
)


class TestLedgerPath:
    """Tests for ledger_path function."""

    def test_ledger_path_invalid_name(self, tmp_path):
        """ledger_path raises ValueError for invalid ledger name."""
        with pytest.raises(ValueError, match="Invalid ledger name"):
            ledger_path("invalid_ledger", base_dir=tmp_path)

    def test_ledger_path_valid_names(self, tmp_path):
        """ledger_path returns valid paths for all LEDGER_NAMES."""
        for name in LEDGER_NAMES:
            path = ledger_path(name, base_dir=tmp_path)
            assert path == tmp_path / f"{name}.json"

    def test_ledger_path_with_base_dir(self, tmp_path):
        """ledger_path uses base_dir when provided."""
        name = LEDGER_NAMES[0]
        path = ledger_path(name, base_dir=tmp_path)
        assert str(tmp_path) in str(path)
        assert path.name == f"{name}.json"

    def test_ledger_path_no_base_dir(self, monkeypatch):
        """ledger_path uses STORAGE_PATH env var when base_dir is None."""
        monkeypatch.setenv("STORAGE_PATH", "/test/storage")
        name = LEDGER_NAMES[0]
        path = ledger_path(name, base_dir=None)
        assert path == Path("/test/storage") / "learning" / f"{name}.json"

    def test_ledger_path_default_storage_path(self, monkeypatch):
        """ledger_path uses ./storage default when STORAGE_PATH not set."""
        monkeypatch.delenv("STORAGE_PATH", raising=False)
        name = LEDGER_NAMES[0]
        path = ledger_path(name, base_dir=None)
        assert path == Path("./storage") / "learning" / f"{name}.json"


class TestLoadLedger:
    """Tests for load_ledger function."""

    def test_load_ledger_empty_directory(self, tmp_path):
        """load_ledger returns empty dict when file doesn't exist."""
        result = load_ledger(LEDGER_NAMES[0], base_dir=tmp_path)
        assert result == {}

    def test_load_ledger_existing_file(self, tmp_path):
        """load_ledger reads and returns dict from existing JSON file."""
        name = LEDGER_NAMES[0]
        test_data = {"key1": {"metric": 100}, "key2": {"metric": 200}}

        path = ledger_path(name, base_dir=tmp_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w') as f:
            json.dump(test_data, f)

        result = load_ledger(name, base_dir=tmp_path)
        assert result == test_data


class TestSaveLedger:
    """Tests for save_ledger function."""

    def test_save_ledger_creates_file(self, tmp_path):
        """save_ledger writes dict to JSON file."""
        name = LEDGER_NAMES[0]
        test_data = {"key1": {"metric": 100}}

        path = save_ledger(name, test_data, base_dir=tmp_path)

        assert path.exists()
        with open(path, 'r') as f:
            saved_data = json.load(f)
        assert saved_data == test_data

    def test_save_ledger_creates_parent_directories(self, tmp_path):
        """save_ledger creates parent directories if they don't exist."""
        name = LEDGER_NAMES[0]
        test_data = {}

        path = save_ledger(name, test_data, base_dir=tmp_path)

        assert path.parent.exists()
        assert path.exists()

    def test_save_ledger_formatting(self, tmp_path):
        """save_ledger uses correct JSON formatting (indent=2, ensure_ascii=False, sort_keys=True)."""
        name = LEDGER_NAMES[0]
        test_data = {"z_key": 1, "a_key": 2}

        path = save_ledger(name, test_data, base_dir=tmp_path)

        with open(path, 'r') as f:
            content = f.read()

        # Check that keys are sorted
        assert content.index("a_key") < content.index("z_key")
        # Check indentation (indent=2)
        assert "\n  " in content

    def test_save_and_load_roundtrip(self, tmp_path):
        """save_ledger and load_ledger roundtrip preserves data."""
        name = LEDGER_NAMES[0]
        test_data = {
            "video1": {"metric": 95.5, "promoted_from": None},
            "video2": {"metric": 87.3, "promoted_from": 85.0}
        }

        save_ledger(name, test_data, base_dir=tmp_path)
        loaded_data = load_ledger(name, base_dir=tmp_path)

        assert loaded_data == test_data

    def test_observation_is_deduplicated_and_keeps_null_with_provenance(self, tmp_path):
        args = dict(value=None, source="youtube_analytics", evidence_id="evidence-1",
                    observed_at="2026-11-20T12:00:00+00:00", base_dir=tmp_path)
        assert record_observation("video_performance", "video:ctr", **args) is True
        assert record_observation("video_performance", "video:ctr", **args) is False
        item = load_ledger("video_performance", base_dir=tmp_path)["video:ctr"]["observations"][0]
        assert item == {"value": None, "source": "youtube_analytics", "evidence_id": "evidence-1",
                        "observed_at": "2026-11-20T12:00:00+00:00", "dimensions": {}}

    def test_atomic_save_leaves_no_temporary_file(self, tmp_path):
        path = save_ledger(LEDGER_NAMES[0], {"observed": {"value": 3}}, base_dir=tmp_path)
        assert json.loads(path.read_text()) == {"observed": {"value": 3}}
        assert list(tmp_path.glob("*.tmp")) == []

    def test_each_canonical_ledger_accepts_nullable_provenance(self, tmp_path):
        ensure_all_ledgers_exist(base_dir=tmp_path)
        for name in LEDGER_NAMES:
            assert record_observation(
                name,
                "sample",
                value=None,
                source="analytics_dimension_unavailable",
                evidence_id=f"{name}:sample",
                observed_at="2026-11-20T12:00:00+00:00",
                dimensions={"format": None, "age_days": None},
                base_dir=tmp_path,
            )
            observation = load_ledger(name, base_dir=tmp_path)["sample"]["observations"][0]
            assert observation["value"] is None
            assert observation["dimensions"] == {"format": None, "age_days": None}

    @pytest.mark.parametrize("value", [True, float("nan"), float("inf"), "12"])
    def test_rejects_non_numeric_or_non_finite_observation(self, tmp_path, value):
        with pytest.raises(ValueError, match="finite number or None"):
            record_observation(
                "video_performance", "sample", value=value, source="test",
                evidence_id="bad-value", base_dir=tmp_path,
            )


class TestEnsureAllLedgersExist:
    """Tests for ensure_all_ledgers_exist function."""

    def test_ensure_all_ledgers_exist_creates_all_six(self, tmp_path):
        """ensure_all_ledgers_exist creates exactly 6 empty ledgers."""
        paths = ensure_all_ledgers_exist(base_dir=tmp_path)

        assert len(paths) == 6
        assert len(paths) == len(LEDGER_NAMES)
        for path in paths:
            assert path.exists()
            with open(path, 'r') as f:
                data = json.load(f)
            assert data == {}

    def test_ensure_all_ledgers_exist_one_per_name(self, tmp_path):
        """ensure_all_ledgers_exist creates one file per LEDGER_NAMES entry."""
        paths = ensure_all_ledgers_exist(base_dir=tmp_path)
        path_names = {p.stem for p in paths}

        assert path_names == set(LEDGER_NAMES)

    def test_ensure_all_ledgers_exist_idempotent(self, tmp_path):
        """ensure_all_ledgers_exist is idempotent (second call doesn't change files)."""
        paths1 = ensure_all_ledgers_exist(base_dir=tmp_path)

        # Save some real data to one ledger
        real_data = {"key1": {"metric": 100}}
        save_ledger(LEDGER_NAMES[0], real_data, base_dir=tmp_path)

        # Call again
        paths2 = ensure_all_ledgers_exist(base_dir=tmp_path)

        # Verify the ledger with real data wasn't overwritten
        loaded = load_ledger(LEDGER_NAMES[0], base_dir=tmp_path)
        assert loaded == real_data

        # Verify paths are the same
        assert paths1 == paths2

    def test_ensure_all_ledgers_exist_preserves_existing_data(self, tmp_path):
        """ensure_all_ledgers_exist doesn't overwrite existing ledgers with real data."""
        # Create one ledger with data
        name = LEDGER_NAMES[0]
        test_data = {"key1": {"metric": 100}, "key2": {"metric": 200}}
        save_ledger(name, test_data, base_dir=tmp_path)

        # Call ensure_all_ledgers_exist
        ensure_all_ledgers_exist(base_dir=tmp_path)

        # Verify the data is still there
        loaded = load_ledger(name, base_dir=tmp_path)
        assert loaded == test_data


class TestRecordCandidateResult:
    """Tests for record_candidate_result function."""

    def test_record_candidate_result_no_baseline_none_candidate(self, tmp_path):
        """record_candidate_result with no baseline and None candidate doesn't promote."""
        name = LEDGER_NAMES[0]
        key = "test_key"

        decision = record_candidate_result(
            name,
            key,
            None,
            base_dir=tmp_path
        )

        assert decision.promoted is False
        assert decision.reason == "IMMATURE_OR_UNAVAILABLE"

        # Verify file wasn't modified
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger == {}

    def test_record_candidate_result_no_baseline_valid_candidate(self, tmp_path):
        """record_candidate_result with no baseline and valid candidate doesn't promote."""
        name = LEDGER_NAMES[0]
        key = "test_key"

        decision = record_candidate_result(
            name,
            key,
            95.0,
            base_dir=tmp_path
        )

        assert decision.promoted is False
        # evaluate_promotion returns IMMATURE_OR_UNAVAILABLE when baseline is None
        assert decision.reason == "IMMATURE_OR_UNAVAILABLE"

        # Verify file wasn't modified
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger == {}

    def test_record_candidate_result_promotes_when_improvement_threshold_met(self, tmp_path):
        """record_candidate_result promotes when improvement >= min_improvement."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 100.0
        candidate = 111.0  # 11% improvement, >= 10% threshold

        # Set baseline
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            min_improvement=0.10
        )

        assert decision.promoted is True
        assert decision.reason == "PROMOTED"
        assert decision.improvement == pytest.approx(0.11, abs=0.001)

        # Verify file was updated
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger[key]["metric"] == candidate
        assert ledger[key]["promoted_from"] == baseline

    def test_record_candidate_result_rejects_below_threshold(self, tmp_path):
        """record_candidate_result doesn't promote when improvement < min_improvement."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 100.0
        candidate = 105.0  # 5% improvement, < 10% threshold

        # Set baseline
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            min_improvement=0.10
        )

        assert decision.promoted is False
        assert decision.reason == "IMPROVEMENT_BELOW_THRESHOLD"

        # Verify file wasn't modified
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger[key]["metric"] == baseline

    def test_record_candidate_result_rejects_regression(self, tmp_path):
        """record_candidate_result doesn't promote when regression exceeds tolerance."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 100.0
        candidate = 94.0  # 6% regression, exceeds 5% tolerance

        # Set baseline
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            max_regression=0.05
        )

        assert decision.promoted is False
        assert decision.reason == "REGRESSION_EXCEEDS_TOLERANCE"
        assert decision.improvement == pytest.approx(-0.06, abs=0.001)

        # Verify file wasn't modified
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger[key]["metric"] == baseline

    def test_record_candidate_result_within_regression_tolerance(self, tmp_path):
        """record_candidate_result allows regression within tolerance."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 100.0
        candidate = 96.0  # 4% regression, within 5% tolerance

        # Set baseline
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            max_regression=0.05,
            min_improvement=0.10  # Won't meet this threshold
        )

        # Should be rejected due to improvement threshold, not regression
        assert decision.promoted is False
        assert decision.reason == "IMPROVEMENT_BELOW_THRESHOLD"

    def test_record_candidate_result_custom_thresholds(self, tmp_path):
        """record_candidate_result respects custom min_improvement and max_regression."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 100.0
        candidate = 103.0  # 3% improvement

        # Set baseline
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        # With stricter threshold, should reject
        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            min_improvement=0.05  # 5% threshold, candidate is 3%
        )

        assert decision.promoted is False
        assert decision.reason == "IMPROVEMENT_BELOW_THRESHOLD"

        # With looser threshold, should promote
        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path,
            min_improvement=0.02  # 2% threshold, candidate is 3%
        )

        assert decision.promoted is True

    def test_record_candidate_result_multiple_keys(self, tmp_path):
        """record_candidate_result handles multiple keys in the same ledger."""
        name = LEDGER_NAMES[0]
        key1 = "key1"
        key2 = "key2"

        # Set up ledger with two baselines
        initial_data = {
            key1: {"metric": 100.0},
            key2: {"metric": 200.0}
        }
        save_ledger(name, initial_data, base_dir=tmp_path)

        # Promote one key
        decision1 = record_candidate_result(
            name,
            key1,
            112.0,  # 12% improvement
            base_dir=tmp_path
        )

        assert decision1.promoted is True

        # Check that only key1 was updated
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger[key1]["metric"] == 112.0
        assert ledger[key2]["metric"] == 200.0  # unchanged

    def test_record_candidate_result_baseline_zero(self, tmp_path):
        """record_candidate_result handles baseline of zero."""
        name = LEDGER_NAMES[0]
        key = "test_key"
        baseline = 0.0
        candidate = 5.0

        # Set baseline to zero
        save_ledger(name, {key: {"metric": baseline}}, base_dir=tmp_path)

        decision = record_candidate_result(
            name,
            key,
            candidate,
            base_dir=tmp_path
        )

        # When baseline is 0, evaluate_promotion should handle it specially
        assert decision.promoted is True
        assert decision.reason == "IMPROVED"

        # Verify file was updated
        ledger = load_ledger(name, base_dir=tmp_path)
        assert ledger[key]["metric"] == candidate
