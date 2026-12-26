"""SEO packaging experiments: record each applied channel change and decide later.

Every applied change is stored in the ``seo_packaging`` ledger under the key
``<video_id>:experiment:<n>``. The opening observation has source ``experiment``
and its dimensions describe the change; the closing observation has source
``experiment_result`` and carries the verdict. A status is derived from the
presence of the closing observation (the ledger is append-only).

A single success never becomes a rule: results carry ``is_rule: False`` and
``n: 1``. ``eligible_for_pattern`` is True only for a promotion of a pattern that
already has at least two earlier promotions.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from .ledger_store import load_ledger, record_observation
from .ledgers import evaluate_promotion

LEDGER = "seo_packaging"
VALID_KINDS = frozenset({"title", "description", "tags", "cover", "channel", "chapters"})
VALID_WINDOWS = (2, 7, 14, 28)
METRICS = ("views", "minutes_watched", "avg_view_percentage", "subscribers_gained")
PRIMARY_METRIC = "views"
REST_DAYS = 28
EXPERIMENT_MARKER = ":experiment:"
OPEN = "OPEN"
CLOSED = "CLOSED"
REGRESSION_REASON = "REGRESSION_EXCEEDS_TOLERANCE"


def _require_aware(value: datetime, name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")


def _finite_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _experiment_key(video_id: str, n: int) -> str:
    return f"{video_id}{EXPERIMENT_MARKER}{n}"


def _parse_key(key: str) -> tuple[str, int] | None:
    video_id, sep, number = key.rpartition(EXPERIMENT_MARKER)
    if not sep or not number.isdigit():
        return None
    return video_id, int(number)


def _collect(base_dir: Path | str | None) -> list[dict[str, Any]]:
    """Return every experiment in the ledger with its derived status, ordered by key number."""
    ledger = load_ledger(LEDGER, base_dir=base_dir)
    experiments: list[dict[str, Any]] = []
    for key, record in ledger.items():
        parsed = _parse_key(key)
        if parsed is None:
            continue
        video_id, n = parsed
        observations = record.get("observations", [])
        opening = next((o for o in observations if o.get("source") == "experiment"), None)
        if opening is None:
            continue
        closing = next((o for o in observations if o.get("source") == "experiment_result"), None)
        dims = opening.get("dimensions", {})
        experiments.append(
            {
                "key": key,
                "video_id": video_id,
                "n": n,
                "kind": dims.get("kind"),
                "pattern_id": dims.get("pattern_id"),
                "applied_at": dims.get("applied_at"),
                "window_days": dims.get("window_days"),
                "status": CLOSED if closing is not None else OPEN,
                "dimensions": dims,
                "result": closing.get("dimensions") if closing is not None else None,
            }
        )
    experiments.sort(key=lambda item: (item["video_id"], item["n"]))
    return experiments


def open_experiment(
    base_dir: Path | str | None,
    *,
    video_id: str,
    kind: str,
    before_sha256: str,
    after_sha256: str,
    applied_at: datetime,
    pattern_id: str | None,
    baseline: dict[str, float | None],
    control_before: dict[str, float | None] | None = None,
    window_days: int = 7,
) -> str:
    """Record an applied change as an OPEN experiment and return its ledger key.

    Raises:
        ValueError: invalid input, a second ``title`` experiment for the same video,
            or any experiment for a video that had one applied less than 28 days ago.
    """
    if not video_id or not video_id.strip():
        raise ValueError("video_id is required")
    if kind not in VALID_KINDS:
        raise ValueError(f"invalid kind {kind!r}; must be one of {sorted(VALID_KINDS)}")
    if window_days not in VALID_WINDOWS:
        raise ValueError(f"window_days must be one of {VALID_WINDOWS}")
    _require_aware(applied_at, "applied_at")

    existing = [e for e in _collect(base_dir) if e["video_id"] == video_id]
    if kind == "title" and any(e["kind"] == "title" for e in existing):
        raise ValueError(
            f"video {video_id!r} already has a title experiment; do not change its title again"
        )
    for item in existing:
        if item["applied_at"] is None:
            continue
        other = datetime.fromisoformat(item["applied_at"])
        if abs(applied_at - other) < timedelta(days=REST_DAYS):
            raise ValueError(
                f"video {video_id!r} had an experiment applied less than {REST_DAYS} days ago ({item['key']})"
            )

    n = max((e["n"] for e in existing), default=0) + 1
    key = _experiment_key(video_id, n)
    dimensions = {
        "video_id": video_id,
        "kind": kind,
        "before_sha256": before_sha256,
        "after_sha256": after_sha256,
        "applied_at": applied_at.isoformat(),
        "pattern_id": pattern_id,
        "baseline": dict(baseline),
        "control_before": dict(control_before) if control_before is not None else None,
        "window_days": window_days,
        "status": OPEN,
    }
    recorded = record_observation(
        LEDGER,
        key,
        value=None,
        source="experiment",
        evidence_id=f"{key}:open",
        observed_at=applied_at,
        dimensions=dimensions,
        base_dir=base_dir,
    )
    if not recorded:
        raise ValueError(f"experiment {key!r} was already recorded")
    return key


def due_experiments(base_dir: Path | str | None, now: datetime) -> list[dict[str, Any]]:
    """Return OPEN experiments whose measurement window has already ended."""
    _require_aware(now, "now")
    due: list[dict[str, Any]] = []
    for item in _collect(base_dir):
        if item["status"] != OPEN or item["applied_at"] is None or item["window_days"] is None:
            continue
        window_ends_at = datetime.fromisoformat(item["applied_at"]) + timedelta(
            days=item["window_days"]
        )
        if window_ends_at <= now:
            due.append({**item, "window_ends_at": window_ends_at.isoformat()})
    return due


def _metric_names(baseline: dict[str, Any]) -> list[str]:
    names = list(METRICS)
    names.extend(metric for metric in baseline if metric not in names)
    return names


def close_experiment(
    base_dir: Path | str | None,
    key: str,
    *,
    after: dict[str, float | None],
    control_after: dict[str, float | None] | None = None,
    now: datetime,
    sem_amostra: bool = False,
) -> dict[str, Any]:
    """Measure an OPEN experiment against its baseline and record the verdict.

    Verdicts:
        promote: views improved by at least 10% and no metric regressed more than 5%.
        rollback: some metric regressed more than 5%.
        keep_observing: anything in between.
        inconclusive: no metric is comparable.
        sem_amostra: the caller found too few views to judge (``sem_amostra=True``).
            Never eligible for a pattern and never a rollback; the ratios are kept
            only for reference.

    ``after`` is stored in the result so later reports can sum the "depois" views.

    Missing or unusable values are listed in ``missing`` and never become zero.
    When the experiment was opened with ``control_before``, each ratio is divided
    by the control ratio for the same metric, so channel-wide changes do not count.

    Raises:
        ValueError: unknown key, experiment already closed, or naive ``now``.
    """
    _require_aware(now, "now")
    all_experiments = _collect(base_dir)
    experiment = next((e for e in all_experiments if e["key"] == key), None)
    if experiment is None:
        raise ValueError(f"unknown experiment {key!r}")
    if experiment["status"] == CLOSED:
        raise ValueError(f"experiment {key!r} is already closed")

    dims = experiment["dimensions"]
    baseline = dims.get("baseline") or {}
    control_before = dims.get("control_before")
    control_used = control_before is not None

    ratios: dict[str, float] = {}
    raw_ratios: dict[str, float] = {}
    missing: list[str] = []
    for metric in _metric_names(baseline):
        base = baseline.get(metric)
        candidate = after.get(metric)
        if not (_finite_number(base) and base > 0 and _finite_number(candidate) and candidate >= 0):
            missing.append(metric)
            continue
        ratio = candidate / base
        raw_ratios[metric] = ratio
        if control_used:
            if control_after is None:
                missing.append(metric)
                continue
            c_before = control_before.get(metric)
            c_after = control_after.get(metric)
            if not (
                _finite_number(c_before)
                and c_before > 0
                and _finite_number(c_after)
                and c_after >= 0
            ):
                missing.append(metric)
                continue
            control_ratio = c_after / c_before
            if control_ratio == 0:
                missing.append(metric)
                continue
            ratio = ratio / control_ratio
        ratios[metric] = ratio

    # evaluate_promotion(baseline, candidate) with baseline 1.0 turns a ratio into an
    # improvement; its default thresholds (10% to promote, 5% regression) are the ones used.
    decisions = {metric: evaluate_promotion(1.0, ratio) for metric, ratio in ratios.items()}
    improvement = {metric: decision.improvement for metric, decision in decisions.items()}
    if not ratios:
        verdict, reason = "inconclusive", "NO_COMPARABLE_METRIC"
    elif any(decision.reason == REGRESSION_REASON for decision in decisions.values()):
        verdict, reason = "rollback", REGRESSION_REASON
    elif PRIMARY_METRIC in decisions and decisions[PRIMARY_METRIC].promoted:
        verdict, reason = "promote", decisions[PRIMARY_METRIC].reason
    else:
        verdict, reason = "keep_observing", "NOT_YET_CONCLUSIVE"
    if sem_amostra:
        verdict, reason = "sem_amostra", "AMOSTRA_INSUFICIENTE"

    pattern_id = dims.get("pattern_id")
    prior_promotions = sum(
        1
        for item in all_experiments
        if item["key"] != key
        and pattern_id is not None
        and item["pattern_id"] == pattern_id
        and item["result"] is not None
        and item["result"].get("verdict") == "promote"
    )
    eligible = verdict == "promote" and pattern_id is not None and prior_promotions >= 2

    closed_at = now.isoformat()
    result: dict[str, Any] = {
        "key": key,
        "video_id": experiment["video_id"],
        "kind": experiment["kind"],
        "pattern_id": pattern_id,
        "verdict": verdict,
        "reason": reason,
        "primary_metric": PRIMARY_METRIC,
        "after": dict(after),
        "ratios": ratios,
        "raw_ratios": raw_ratios,
        "improvement": improvement,
        "missing": missing,
        "control_used": control_used,
        "prior_promotions": prior_promotions,
        "closed_at": closed_at,
        "status": CLOSED,
        "is_rule": False,
        "n": 1,
        "eligible_for_pattern": eligible,
    }
    record_observation(
        LEDGER,
        key,
        value=ratios.get(PRIMARY_METRIC),
        source="experiment_result",
        evidence_id=f"{key}:result",
        observed_at=now,
        dimensions=result,
        base_dir=base_dir,
    )
    return result


def experiments_for(base_dir: Path | str | None, video_id: str) -> list[dict[str, Any]]:
    """Return every experiment recorded for a video, in order of number."""
    return [item for item in _collect(base_dir) if item["video_id"] == video_id]


__all__ = [
    "VALID_KINDS",
    "close_experiment",
    "due_experiments",
    "experiments_for",
    "open_experiment",
]
