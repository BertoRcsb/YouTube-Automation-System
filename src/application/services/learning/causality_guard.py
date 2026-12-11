"""Causality guard: prevents unsupported causal claims without compatible experiments.

This module enforces the rule: "Registrar associação como correlação, nunca
causalidade sem experimento compatível" (T04 from the master plan).

Only causal claims backed by A/B tests or holdout experiments are allowed.
Correlation claims need no experiment backing.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

import structlog

logger = structlog.get_logger(__name__)


class UnsupportedCausalClaimError(ValueError):
    """Raised when a causal claim lacks a compatible experiment backing."""

    pass


@dataclass(frozen=True)
class AssociationClaim:
    """Represents an observed association (correlation or causal) with optional experiment backing.

    Attributes:
        description: Non-empty description of the observed association.
        claim_type: Either "correlation" or "causal".
        experiment_id: Optional reference to a compatible controlled experiment.
        experiment_kind: Type of experiment: "ab_test", "holdout", or "none" (default).
    """

    description: str
    claim_type: Literal["correlation", "causal"]
    experiment_id: str | None = None
    experiment_kind: Literal["ab_test", "holdout", "none"] = "none"

    def __post_init__(self) -> None:
        """Validate description is non-empty."""
        if not self.description or not self.description.strip():
            raise ValueError("description must be non-empty")


def enforce_correlation_only(claim: AssociationClaim) -> AssociationClaim:
    """Enforce that causal claims are backed by compatible experiments.

    Correlation claims always pass. Causal claims must have both a non-empty
    experiment_id and experiment_kind in {"ab_test", "holdout"}.

    Args:
        claim: The association claim to validate.

    Returns:
        The unchanged claim if valid.

    Raises:
        UnsupportedCausalClaimError: If a causal claim lacks experiment backing.
    """
    if claim.claim_type == "correlation":
        return claim

    # Causal claim: must have experiment backing
    if not claim.experiment_id or claim.experiment_kind == "none":
        raise UnsupportedCausalClaimError(
            f"Causal claim requires experiment_id and experiment_kind in {{'ab_test', 'holdout'}}. "
            f"Got experiment_id={claim.experiment_id!r}, experiment_kind={claim.experiment_kind!r}"
        )

    return claim


def downgrade_to_correlation(claim: AssociationClaim) -> AssociationClaim:
    """Convert a claim to correlation, preserving other fields.

    This is a convenience function for callers who want to record an association
    as correlation without risking UnsupportedCausalClaimError.

    Args:
        claim: The original claim.

    Returns:
        A new claim with claim_type="correlation", preserving description/experiment_id/experiment_kind.
    """
    return replace(claim, claim_type="correlation")
