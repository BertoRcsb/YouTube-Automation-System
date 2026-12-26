"""Cohort ranking: which videos most need improvement, using only what the API serves.

CTR and impressions are not available through the API, so each video is compared
with the median of its own cohort: same format and same age (2, 7 or 28 days).
Metrics the API did not return are listed in ``missing`` and never count as zero.
Pure functions: no reads, no writes.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

# Metric name -> weight. The weights of the metrics present are renormalized.
WEIGHTS: dict[str, float] = {
    "views": 0.4,
    "minutes_watched": 0.3,
    "avg_view_percentage": 0.2,
    "subscribers_gained": 0.1,
}

REASON_SMALL_COHORT = "coorte pequena"
REASON_REST = "descanso"
REASON_NEW = "vídeo novo"
REASON_STUDIO = "teste do Studio"
REASON_ZERO_MEDIAN = "mediana zero"
REASON_NO_METRIC = "sem métrica comparável"


@dataclass(frozen=True)
class VideoObservation:
    """One video at one age, with the metrics the API returned (None = not returned)."""

    video_id: str
    format: str  # "live" | "video" | "short"
    age_days: int  # 2, 7 or 28
    views: float | None
    minutes_watched: float | None
    avg_view_percentage: float | None
    subscribers_gained: float | None
    last_optimized_days_ago: int | None = None
    published_days_ago: int | None = None
    in_studio_experiment: bool = False


@dataclass(frozen=True)
class RankedVideo:
    """A video with its need-for-improvement score (0 to 1, higher = more need)."""

    video_id: str
    format: str
    score: float
    reasons: tuple[str, ...]
    cohort_size: int
    missing: tuple[str, ...]


def _value(observation: VideoObservation, metric: str) -> float | None:
    metrics = {
        "views": observation.views,
        "minutes_watched": observation.minutes_watched,
        "avg_view_percentage": observation.avg_view_percentage,
        "subscribers_gained": observation.subscribers_gained,
    }
    return metrics[metric]


def _exclusion_reasons(
    observation: VideoObservation, rest_days: int, min_age_days: int
) -> list[str]:
    reasons = []
    last = observation.last_optimized_days_ago
    if last is not None and last < rest_days:
        reasons.append(REASON_REST)
    published = observation.published_days_ago
    if published is not None and published < min_age_days:
        reasons.append(REASON_NEW)
    if observation.in_studio_experiment:
        reasons.append(REASON_STUDIO)
    return reasons


def _score_video(
    observation: VideoObservation, cohort: list[VideoObservation]
) -> tuple[float, list[str], tuple[str, ...]]:
    """Weighted gap against the cohort medians; returns (score, reasons, missing)."""
    reasons: list[str] = []
    missing: list[str] = []
    weighted_gap = 0.0
    used_weight = 0.0
    for metric, weight in WEIGHTS.items():
        value = _value(observation, metric)
        if value is None:
            missing.append(metric)
            continue
        cohort_values = [
            measured for other in cohort if (measured := _value(other, metric)) is not None
        ]
        median = statistics.median(cohort_values)
        if median == 0:
            reasons.append(f"{metric}: {REASON_ZERO_MEDIAN}")
            continue
        gap = min(1.0, max(0.0, 1.0 - value / median))
        used_weight += weight
        weighted_gap += weight * gap
        if gap > 0:
            reasons.append(f"{metric}: {gap * 100:.0f}% abaixo da mediana da coorte")
    if used_weight == 0:
        reasons.append(REASON_NO_METRIC)
        return 0.0, reasons, tuple(missing)
    return weighted_gap / used_weight, reasons, tuple(missing)


def rank_by_cohort(
    observations: Iterable[VideoObservation],
    *,
    min_cohort: int = 3,
    rest_days: int = 28,
    min_age_days: int = 7,
) -> list[RankedVideo]:
    """Rank videos by how far they fall below their cohort (format and age).

    A video in a cohort smaller than ``min_cohort`` gets score 0.0 and the reason
    "coorte pequena" instead of a guess. A video optimized less than ``rest_days``
    ago, published less than ``min_age_days`` ago, or in a Studio experiment gets
    score 0.0 with the reason. Ties are ordered by ``video_id``.
    """
    observations = list(observations)
    cohorts: dict[tuple[str, int], list[VideoObservation]] = defaultdict(list)
    for observation in observations:
        cohorts[(observation.format, observation.age_days)].append(observation)

    ranked = []
    metric_reasons: list[str]
    for observation in observations:
        cohort = cohorts[(observation.format, observation.age_days)]
        exclusion = _exclusion_reasons(observation, rest_days, min_age_days)
        if len(cohort) < min_cohort:
            score, metric_reasons, missing = 0.0, [], _missing(observation)
            reasons = [*exclusion, REASON_SMALL_COHORT]
        elif exclusion:
            score, metric_reasons, missing = 0.0, [], _missing(observation)
            reasons = exclusion
        else:
            score, metric_reasons, missing = _score_video(observation, cohort)
            reasons = metric_reasons
        ranked.append(
            RankedVideo(
                video_id=observation.video_id,
                format=observation.format,
                score=score,
                reasons=tuple(reasons),
                cohort_size=len(cohort),
                missing=missing,
            )
        )

    ranked.sort(key=lambda video: (-video.score, video.video_id))
    return ranked


def _missing(observation: VideoObservation) -> tuple[str, ...]:
    return tuple(metric for metric in WEIGHTS if _value(observation, metric) is None)
