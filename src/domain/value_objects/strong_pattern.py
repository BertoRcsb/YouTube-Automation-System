"""
StrongPattern value object for memória forte and aprendizagem pós-publicação (T04).

Versioned pattern with state management (CANDIDATE → VALIDATED → DEMOTED/INVALIDATED).
Represents research findings, tags, keywords, hooks, retention, CTR, engagement patterns, etc.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

PatternState = Literal["CANDIDATE", "VALIDATED", "DEMOTED", "INVALIDATED"]


class InvalidStrongPatternError(ValueError):
    """Raised when StrongPattern constraints are violated."""
    pass


class PatternPromotionError(ValueError):
    """Raised when pattern state promotion fails validation."""
    pass


@dataclass(frozen=True)
class StrongPattern:
    """
    Immutable value object representing a strong pattern.

    Attrs:
        version: Pattern version (>=1).
        scope: Pattern domain (e.g., "tags", "keywords", "hooks", "retention", "ctr",
                "avd_avp", "engagement_per_mille", "schedule", "visual").
        signal_observed: Short description of the observed signal.
        direction: Whether the signal is positive or negative.
        effect_size: Magnitude of the effect (e.g., 0.15 for 15% uplift).
        confidence_class: Confidence level of the pattern.
        evidence_ids: Immutable collection of evidence references (non-empty).
        valid_from: Timezone-aware datetime when pattern becomes valid.
        valid_until: Optional end date for pattern validity (must be > valid_from if provided).
        state: Current state of the pattern.
    """

    version: int
    scope: str
    signal_observed: str
    direction: Literal["positive", "negative"]
    effect_size: float
    confidence_class: Literal["low", "medium", "high"]
    evidence_ids: tuple[str, ...]
    valid_from: datetime
    valid_until: datetime | None
    state: PatternState = "CANDIDATE"

    def __post_init__(self) -> None:
        """Validate invariants."""
        if self.version < 1:
            raise InvalidStrongPatternError(f"version must be >= 1, got {self.version}")

        if not self.evidence_ids:
            raise InvalidStrongPatternError("evidence_ids must not be empty")

        if self.valid_from.tzinfo is None:
            raise InvalidStrongPatternError("valid_from must be timezone-aware")

        if self.valid_until is not None:
            if self.valid_until.tzinfo is None:
                raise InvalidStrongPatternError("valid_until must be timezone-aware")
            if self.valid_until <= self.valid_from:
                raise InvalidStrongPatternError(
                    f"valid_until ({self.valid_until}) must be > valid_from ({self.valid_from})"
                )


def promote_to_validated(
    pattern: StrongPattern,
    *,
    external_repetition_count: int,
    own_publication_count: int
) -> StrongPattern:
    """
    Promote a CANDIDATE pattern to VALIDATED state.

    Promotion succeeds only if:
    - Pattern is in CANDIDATE state
    - external_repetition_count >= 1 OR own_publication_count >= 3

    Args:
        pattern: The pattern to promote.
        external_repetition_count: Number of times pattern was observed externally.
        own_publication_count: Number of own comparable publications using this pattern.

    Returns:
        New StrongPattern instance with state=VALIDATED.

    Raises:
        PatternPromotionError: If pattern is not CANDIDATE or promotion criteria not met.
    """
    if pattern.state != "CANDIDATE":
        raise PatternPromotionError(
            f"Can only promote from CANDIDATE state, pattern is in {pattern.state}"
        )

    if external_repetition_count < 1 and own_publication_count < 3:
        raise PatternPromotionError(
            f"Promotion requires external_repetition_count >= 1 OR own_publication_count >= 3; "
            f"got external_repetition_count={external_repetition_count}, "
            f"own_publication_count={own_publication_count}"
        )

    return replace(pattern, state="VALIDATED")


def demote_or_invalidate(
    pattern: StrongPattern,
    *,
    contradicted: bool
) -> StrongPattern:
    """
    Demote or invalidate a pattern when contradicted by evidence.

    Behavior:
    - If contradicted=False: return pattern unchanged.
    - If contradicted=True and state=VALIDATED: demote to DEMOTED.
    - If contradicted=True and state in (CANDIDATE, DEMOTED, INVALIDATED): demote to INVALIDATED.

    Args:
        pattern: The pattern to update.
        contradicted: Whether pattern is contradicted by new evidence.

    Returns:
        New (or same) StrongPattern instance with updated state or unchanged.
    """
    if not contradicted:
        return pattern

    if pattern.state == "VALIDATED":
        return replace(pattern, state="DEMOTED")
    else:
        # CANDIDATE, DEMOTED, or already INVALIDATED all become INVALIDATED
        return replace(pattern, state="INVALIDATED")


def evaluate_pattern_promotion(*, baseline: float | None, candidate: float | None,
                               minimum_improvement: float = 0.10,
                               maximum_regression: float = 0.05) -> bool:
    """Return whether a candidate is safe to promote.

    Missing observations never promote. A candidate needs at least +10% and
    may not regress by more than 5%; this is deliberately pure and does not
    mutate or delete any stored pattern.
    """
    if baseline is None or candidate is None:
        return False
    if baseline == 0:
        return candidate > 0
    delta = (candidate - baseline) / abs(baseline)
    return delta >= minimum_improvement and delta >= -maximum_regression
