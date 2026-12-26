"""Editorial scoring and time slots for the two-per-day Shorts experiment."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

BRASILIA = ZoneInfo("America/Sao_Paulo")

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "shorts_experiment.yaml"

# Exact values this module hardcoded before becoming config-driven. Used only
# when config/shorts_experiment.yaml (or its SHORTS_EXPERIMENT_CONFIG override)
# is missing, unreadable, or malformed, so the experiment schedule never
# crashes or silently changes just because an optional file is absent --
# mirrors the "never raises" fallback philosophy of SeriesTemplates.load().
_FALLBACK_CONFIG: dict[str, Any] = {
    "first_day": "2026-11-20",
    "days": 14,
    "slots": ["11:00", "19:00"],
    "min_score": 80,
}


def _config_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    override = os.getenv("SHORTS_EXPERIMENT_CONFIG")
    return Path(override) if override else DEFAULT_CONFIG_PATH


def load_shorts_experiment_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load first_day/days/slots/min_score for the Shorts experiment.

    Reads config/shorts_experiment.yaml by default, overridable via the
    SHORTS_EXPERIMENT_CONFIG environment variable or an explicit `path`.
    Never raises: a missing/invalid file (or a file missing individual keys)
    falls back to the documented defaults field by field.
    """
    file_path = _config_path(path)
    try:
        with file_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError):
        data = None
    if not isinstance(data, dict):
        data = {}
    return {**_FALLBACK_CONFIG, **data}


def _parse_slots(values: Iterable[Any]) -> tuple[time, ...]:
    return tuple(time.fromisoformat(str(value)) for value in values)


_CONFIG = load_shorts_experiment_config()
FIRST_DAY = date.fromisoformat(str(_CONFIG["first_day"]))
DAYS = int(_CONFIG["days"])
END_DAY = FIRST_DAY + timedelta(days=DAYS)
SLOTS = _parse_slots(_CONFIG["slots"])
MIN_SCORE = int(_CONFIG["min_score"])
CHECKPOINTS_HOURS = (24, 48, 168)
WEIGHTS = {
    "first_second_impact": 30,
    "retention": 25,
    "action": 20,
    "audiovisual": 15,
    "engagement": 10,
}


def score_candidate(
    editorial: Mapping[str, int],
    *,
    hook_delay: float | None,
) -> dict:
    """Translate the existing visual rubric into weighted editorial estimates.

    Audiovisual legibility and engagement are editorial estimates here. The
    renderer measures audiovisual quality separately, and Analytics measures
    actual audience response after publication.
    """
    immediate = hook_delay is not None and 0 <= hook_delay < 1
    ratings = {
        "first_second_impact": editorial["hook_strength"] if immediate else 0,
        "retention": (editorial["progression"] + editorial["payoff"]) / 2,
        "action": (editorial["risk"] + editorial["clarity"]) / 2,
        "audiovisual": editorial["final_legibility"],
        "engagement": (editorial["payoff"] + editorial["hook_strength"]) / 2,
    }
    points = {key: round(value * WEIGHTS[key] / 5, 2) for key, value in ratings.items()}
    return {
        "score": round(sum(points.values()), 2),
        "points": points,
        "weights": WEIGHTS,
        "method": "visual_rubric_editorial_estimate",
        "action_in_first_second": immediate,
    }


def experiment_slots(
    *,
    now: datetime,
    occupied: Iterable[datetime],
    start_day: date = FIRST_DAY,
) -> list[datetime]:
    """Return future, unoccupied slots inside the experiment, in Brasília time."""
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    booked = list(occupied)
    if any(moment.utcoffset() is None for moment in booked):
        raise ValueError("occupied slots must be timezone-aware")
    booked = [moment.astimezone(BRASILIA) for moment in booked]
    slots = []
    for offset in range((END_DAY - max(start_day, FIRST_DAY)).days):
        day = max(start_day, FIRST_DAY) + timedelta(days=offset)
        same_day = [moment for moment in booked if moment.date() == day]
        free = max(0, len(SLOTS) - len(same_day))
        for slot in SLOTS:
            moment = datetime.combine(day, slot, tzinfo=BRASILIA)
            if (
                free
                and moment > now
                and all(abs(moment - existing) >= timedelta(hours=8) for existing in same_day)
            ):
                slots.append(moment)
                free -= 1
    return slots
