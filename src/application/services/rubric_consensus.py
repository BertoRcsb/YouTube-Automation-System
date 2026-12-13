"""Consensus building from multiple judge verdicts."""

from __future__ import annotations

from dataclasses import dataclass

from src.application.services.rubric_validation import ValidatedJudgement


@dataclass(frozen=True, slots=True)
class ConsensusResult:
    """Result of consensing multiple judge verdicts."""

    scores: dict[str, int]  # dimension -> minimum score
    total: int  # sum of all dimension scores
    judges_disagree: bool  # any dimension has dispersion >= 2
    dispersion: dict[str, int]  # dimension -> (max - min) across judges
    judge_count: int
    auto_pass_allowed: bool  # meets all auto-pass criteria
    hard_gates: dict[str, bool]  # event_by_1_5_seconds, etc. from input
    reasons: list[str]  # all reasons why auto_pass_allowed is False


def consense(
    judgements: list[ValidatedJudgement],
    *,
    hard_gates: dict[str, bool],
    degraded_tier: bool,
    auto_pass_min: int = 26,
) -> ConsensusResult:
    """
    Build consensus from multiple validated judge verdicts.

    Args:
        judgements: List of ValidatedJudgement from different providers/models
        hard_gates: Pre-computed hard gates (event_by_1_5_seconds, etc.)
                   These NEVER come from judges
        degraded_tier: True if budget exhausted or only free provider available
        auto_pass_min: Minimum total score to auto-pass (default 26, margin above 24)

    Returns:
        ConsensusResult with consensus scores and auto_pass decision

    Consensus logic (minimum selection):
    - score[dim] = min(values from all judges) for each dimension
    - Use minimum, not average (average is inflatable by one optimistic judge)
    - Requires >= 2 judges; with 1, auto_pass_allowed=False
    - Dispersion = max - min per dimension
    - If any dimension has dispersion >= 2: judges_disagree=True, auto_pass_allowed=False
    - degraded_tier=True blocks auto_pass even with perfect scores
    - total must be >= 24 (contract), but auto_pass needs >= 26 (margin)
    - Hard gates (all True) + no disagreement + >= 2 judges + not degraded -> auto_pass
    """
    reasons: list[str] = []

    # Initialize consensus with empty scores if no judgements
    if not judgements:
        return ConsensusResult(
            scores={},
            total=0,
            judges_disagree=False,
            dispersion={},
            judge_count=0,
            auto_pass_allowed=False,
            hard_gates=hard_gates,
            reasons=["no judgements provided"],
        )

    judge_count = len(judgements)

    # Require at least 2 judges for auto-pass
    if judge_count < 2:
        reasons.append(f"only {judge_count} judge(s), need >= 2")

    # Collect all dimensions and scores
    all_dimensions: set[str] = set()
    dimension_values: dict[str, list[int]] = {}

    for judgement in judgements:
        for dimension, score in judgement.scores.items():
            all_dimensions.add(dimension)
            if dimension not in dimension_values:
                dimension_values[dimension] = []
            dimension_values[dimension].append(score.value)

    # Build consensus using minimum
    scores: dict[str, int] = {}
    dispersion: dict[str, int] = {}
    judges_disagree = False

    for dimension in sorted(all_dimensions):
        values = dimension_values.get(dimension, [])
        if values:
            min_val = min(values)
            max_val = max(values)
            scores[dimension] = min_val
            disp = max_val - min_val
            dispersion[dimension] = disp
            if disp >= 2:
                judges_disagree = True
                reasons.append(f"{dimension} has dispersion {disp} (judges disagree)")

    total = sum(scores.values())

    # Build auto_pass decision
    auto_pass_allowed = True

    # Check if total meets auto_pass threshold (>= 26, not just contract minimum of 24)
    if total < auto_pass_min:
        auto_pass_allowed = False
        reasons.append(f"total {total} < auto_pass_min {auto_pass_min}")

    # Check hard gates
    for gate_name, gate_value in hard_gates.items():
        if not gate_value:
            auto_pass_allowed = False
            reasons.append(f"hard_gate {gate_name} failed")

    # Check judges disagree
    if judges_disagree:
        auto_pass_allowed = False

    # Check degraded tier
    if degraded_tier:
        auto_pass_allowed = False
        reasons.append("degraded_tier blocks auto_pass")

    # Check judge count
    if judge_count < 2:
        auto_pass_allowed = False

    return ConsensusResult(
        scores=scores,
        total=total,
        judges_disagree=judges_disagree,
        dispersion=dispersion,
        judge_count=judge_count,
        auto_pass_allowed=auto_pass_allowed,
        hard_gates=hard_gates,
        reasons=reasons,
    )
