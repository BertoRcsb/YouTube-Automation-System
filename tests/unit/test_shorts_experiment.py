from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

from scripts.monitor_shorts_experiment import comparable_rows
from src.application.services.shorts_experiment import (
    BRASILIA,
    DAYS,
    FIRST_DAY,
    MIN_SCORE,
    SLOTS,
    experiment_slots,
    load_shorts_experiment_config,
    score_candidate,
)


def test_opening_outside_first_second_cannot_reach_threshold():
    ratings = dict.fromkeys(("clarity", "hook_strength", "risk", "progression", "payoff", "final_legibility"), 5)
    assert score_candidate(ratings, hook_delay=0.99)["score"] == 100
    assert score_candidate(ratings, hook_delay=1)["score"] == 70
    assert score_candidate(ratings, hook_delay=None)["score"] == 70


def test_slots_respect_existing_shorts_and_fixed_experiment_period():
    now = datetime.combine(FIRST_DAY, datetime.min.time(), tzinfo=BRASILIA)
    slots = experiment_slots(now=now, occupied=[])
    assert len(slots) == DAYS * 2
    assert all((a.hour, b.hour, b - a) == (11, 19, timedelta(hours=8)) for a, b in zip(slots[::2], slots[1::2]))
    assert experiment_slots(now=now, occupied=[slots[0]]) == slots[1:]
    assert experiment_slots(now=now, occupied=[slots[0] + timedelta(hours=2)]) == slots[2:]


def test_comparison_requires_same_measured_age_and_deduplicates():
    published = datetime(2026, 11, 19, 22, tzinfo=UTC)
    row = {
        "video_id": "same",
        "cohort": "four_per_day",
        "format": "short",
        "checkpoint_hours": 24,
        "published_at": published.isoformat(),
        "observed_at": (published + timedelta(hours=24, minutes=5)).isoformat(),
        "metrics": {"views": 0},
        "scope": "elapsed_age",
    }
    late = {**row, "video_id": "late", "observed_at": (published + timedelta(hours=26)).isoformat()}
    daily = {**row, "video_id": "daily", "scope": "calendar_day"}
    duplicate = {**row, "observed_at": (published + timedelta(hours=24, minutes=10)).isoformat(), "metrics": {"views": 8}}
    assert comparable_rows([row, late, daily, duplicate], "four_per_day", 24, "views") == {"videos": 1, "median": 0}
    assert comparable_rows([row], "four_per_day", 24, "shownInFeed") == {"videos": 0, "median": None}


def test_module_constants_match_the_default_config_file():
    """T6: FIRST_DAY/DAYS/SLOTS/MIN_SCORE must come from
    config/shorts_experiment.yaml and equal the values this module hardcoded
    before the config-driven refactor."""
    assert FIRST_DAY.isoformat() == "2026-11-20"
    assert DAYS == 14
    assert SLOTS == (time(11), time(19))
    assert MIN_SCORE == 80


def test_load_shorts_experiment_config_reads_an_overridden_path(tmp_path: Path):
    custom = tmp_path / "custom.yaml"
    custom.write_text(
        "first_day: '2027-01-01'\ndays: 7\nslots: ['09:00']\nmin_score: 50\n",
        encoding="utf-8",
    )

    config = load_shorts_experiment_config(custom)

    assert config == {
        "first_day": "2027-01-01",
        "days": 7,
        "slots": ["09:00"],
        "min_score": 50,
    }


def test_load_shorts_experiment_config_falls_back_on_missing_file(tmp_path: Path):
    config = load_shorts_experiment_config(tmp_path / "does-not-exist.yaml")

    assert config == {
        "first_day": "2026-11-20",
        "days": 14,
        "slots": ["11:00", "19:00"],
        "min_score": 80,
    }


def test_load_shorts_experiment_config_fills_missing_keys_from_defaults(tmp_path: Path):
    partial = tmp_path / "partial.yaml"
    partial.write_text("min_score: 90\n", encoding="utf-8")

    config = load_shorts_experiment_config(partial)

    assert config["min_score"] == 90
    assert config["first_day"] == "2026-11-20"
    assert config["days"] == 14
    assert config["slots"] == ["11:00", "19:00"]


def test_load_shorts_experiment_config_honors_the_env_var_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    custom = tmp_path / "env-custom.yaml"
    custom.write_text("min_score: 42\n", encoding="utf-8")
    monkeypatch.setenv("SHORTS_EXPERIMENT_CONFIG", str(custom))

    config = load_shorts_experiment_config()

    assert config["min_score"] == 42
