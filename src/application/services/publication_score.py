"""Composite publication-quality score gating PUBLIC visibility.

The pipeline's technical quality gate (_quality_gate) only checks that
artifacts exist; this service answers "is the package GOOD enough to go
public?" by combining the available quality signals into a transparent
0-100 composite:

- engagement   (weight 0.35): analysis engagement_score (0-1 scale)
- title        (weight 0.30): TitleScorer TITLE_SCORE (0-100)
- thumbnail    (weight 0.20): ThumbnailQualityGate score (0-100)
- identity     (weight 0.15): content-identity confidence (0-1 scale)

Missing components are BLOCKED in MAX. There is no neutral score for an absent
required signal: absence is unknown and cannot authorize publication.

Threshold: PUBLICATION_SCORE_THRESHOLD (default 90), overridable via the
PUBLICATION_SCORE_THRESHOLD environment variable. Below-threshold runs must
not be flipped to public; private/unlisted uploads are unaffected.
"""

from __future__ import annotations

import os
from typing import Any

PUBLICATION_SCORE_THRESHOLD = 90

WEIGHTS = {
    "engagement": 0.35,
    "title": 0.30,
    "thumbnail": 0.20,
    "identity": 0.15,
}


def publication_score_threshold() -> int:
    """Threshold, overridable via env PUBLICATION_SCORE_THRESHOLD."""
    raw = os.getenv("PUBLICATION_SCORE_THRESHOLD", "").strip()
    if raw:
        try:
            return int(float(raw))
        except ValueError:
            pass
    return PUBLICATION_SCORE_THRESHOLD


def _component(value: float | None, *, scale: float = 1.0) -> dict[str, Any]:
    if value is None:
        return {"score": None, "status": "MISSING_BLOCKING"}
    score = max(0.0, min(100.0, float(value) * scale))
    return {"score": round(score, 2), "status": "MEASURED"}


def compute_publication_score(
    *,
    engagement_score: float | None = None,
    identity_confidence: float | None = None,
    title_score: float | None = None,
    thumbnail_score: float | None = None,
) -> dict[str, Any]:
    """Compute the 0-100 composite with a per-component breakdown.

    Args:
        engagement_score: analysis engagement, 0-1 scale (None if unavailable).
        identity_confidence: content-identity confidence, 0-1 scale.
        title_score: TitleScorer TITLE_SCORE, already 0-100.
        thumbnail_score: ThumbnailQualityGate score, already 0-100.

    Returns:
        {"score", "threshold", "passes", "breakdown", "weakest_components"}
    """
    breakdown = {
        "engagement": _component(engagement_score, scale=100.0),
        "title": _component(title_score),
        "thumbnail": _component(thumbnail_score),
        "identity": _component(identity_confidence, scale=100.0),
    }
    for name, item in breakdown.items():
        item["weight"] = WEIGHTS[name]
        item["weighted"] = (
            round(item["score"] * WEIGHTS[name], 2) if item["score"] is not None else 0.0
        )

    score = round(sum(item["weighted"] for item in breakdown.values()), 2)
    threshold = publication_score_threshold()
    weakest = sorted(
        breakdown,
        key=lambda name: (
            breakdown[name]["score"] is not None,
            breakdown[name]["score"] if breakdown[name]["score"] is not None else -1.0,
        ),
    )[:2]
    return {
        "score": score,
        "threshold": threshold,
        "passes": score >= threshold
        and all(item["status"] == "MEASURED" for item in breakdown.values()),
        "breakdown": breakdown,
        "weakest_components": weakest,
    }
