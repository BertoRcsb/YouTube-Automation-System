"""Validation of individual judge verdicts against the rubric schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class JudgeScore:
    """A single dimension score from a judge, with evidence citation."""

    dimension: str
    value: int
    cites_frame_sha256: str
    observed: str


@dataclass(frozen=True, slots=True)
class ValidatedJudgement:
    """A judge's complete verdict after validation."""

    scores: dict[str, JudgeScore]
    discarded: dict[str, str]  # dimension -> reason for discard
    provider: str
    model: str


def validate_judgement(
    raw: dict[str, Any],
    *,
    verified_frame_hashes: set[str],
    factual_summary: str,
    provider: str,
    model: str,
) -> ValidatedJudgement:
    """
    Validate a raw judgement dictionary against the rubric schema.

    Args:
        raw: The raw judgement dict from a vision model
        verified_frame_hashes: Set of SHA256 hashes of frames actually extracted from video
        factual_summary: Ground truth description (to detect parroting)
        provider: Name of the vision provider (e.g., "claude", "gpt4v")
        model: Model identifier (e.g., "claude-3-5-sonnet-20241022")

    Returns:
        ValidatedJudgement with valid scores and discarded dimensions

    Validation rules (mirror _validate_event_rubric style):
    - value must be integer 0..5; otherwise discard
    - cites_frame_sha256 must be in verified_frame_hashes; otherwise discard
    - observed must be non-empty and different from factual_summary; otherwise discard
    - Always discard invalid dimensions, never zero them
    """
    scores: dict[str, JudgeScore] = {}
    discarded: dict[str, str] = {}

    raw_scores = raw.get("scores", {})
    if not isinstance(raw_scores, Mapping):
        return ValidatedJudgement(
            scores={},
            discarded={
                "all": "scores must be an object"
            },
            provider=provider,
            model=model,
        )

    for dimension, raw_score_data in raw_scores.items():
        if not isinstance(raw_score_data, Mapping):
            discarded[dimension] = "score entry must be an object"
            continue

        # Validate value: must be int 0..5
        value = raw_score_data.get("value")
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5:
            discarded[dimension] = "value must be integer 0..5"
            continue

        # Validate frame hash: must be in verified set
        cites_frame_sha256 = raw_score_data.get("cites_frame_sha256", "")
        if not isinstance(cites_frame_sha256, str):
            discarded[dimension] = "cites_frame_sha256 must be string"
            continue
        if cites_frame_sha256 not in verified_frame_hashes:
            discarded[dimension] = f"cites_frame_sha256 not in verified hashes"
            continue

        # Validate observed: must be non-empty and different from factual_summary
        observed = raw_score_data.get("observed", "")
        if not isinstance(observed, str) or not observed.strip():
            discarded[dimension] = "observed must be non-empty string"
            continue
        if observed.strip().lower() == factual_summary.strip().lower():
            discarded[dimension] = "observed is identical to factual_summary (parroting)"
            continue

        # All validations passed
        scores[dimension] = JudgeScore(
            dimension=dimension,
            value=value,
            cites_frame_sha256=cites_frame_sha256,
            observed=observed,
        )

    return ValidatedJudgement(
        scores=scores,
        discarded=discarded,
        provider=provider,
        model=model,
    )
