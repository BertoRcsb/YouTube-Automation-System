"""Fidelity judgment for thumbnail generation against real reference.

Implements fail-closed gate: rejects generic themes and ensures
visual fidelity to uploaded reference (frame or previous upload).
"""

from __future__ import annotations

from dataclasses import dataclass


MIN_REFERENCE_SIMILARITY: float = 0.6

GENERIC_THEMES = {
    "gaming thumbnail",
    "youtube thumbnail",
    "epic gameplay",
    "video thumbnail",
}


class MissingReferenceError(ValueError):
    """Raised when fidelity evaluation attempted without a real reference."""

    pass


class GenericThemeRejectedError(ValueError):
    """Raised when prompt text matches a generic, non-specific theme."""

    pass


@dataclass(frozen=True)
class FidelityVerdict:
    """Decision on whether a generated thumbnail meets fidelity criteria."""

    approved: bool
    similarity_score: float
    reason: str


def judge_fidelity(
    *,
    similarity_score: float,
    has_real_reference: bool,
    provider_honored_reference: bool,
) -> FidelityVerdict:
    """Decide whether a generated thumbnail can be approved.

    Args:
        similarity_score: Computed similarity [0,1] between generated and reference.
        has_real_reference: Whether a real reference (frame/upload) was provided.
        provider_honored_reference: Whether the provider acknowledged the reference.

    Returns:
        FidelityVerdict with approval decision and reason.

    Raises:
        MissingReferenceError: If has_real_reference is False (fail-closed).
        ValueError: If similarity_score is outside [0,1].
    """
    if not has_real_reference:
        raise MissingReferenceError(
            "Fidelity evaluation requires a real reference (frame or previous upload). "
            "Autoapproval without reference is prohibited."
        )

    if similarity_score < 0 or similarity_score > 1:
        raise ValueError("similarity_score must be between 0 and 1")

    if not provider_honored_reference:
        return FidelityVerdict(
            approved=False,
            similarity_score=similarity_score,
            reason="provider_ignored_reference",
        )

    approved = similarity_score >= MIN_REFERENCE_SIMILARITY
    reason = "fidelity_ok" if approved else "below_similarity_threshold"

    return FidelityVerdict(
        approved=approved,
        similarity_score=similarity_score,
        reason=reason,
    )


def reject_generic_theme(prompt_text: str) -> None:
    """Reject prompts with generic, non-specific themes.

    Args:
        prompt_text: The prompt describing the thumbnail concept.

    Raises:
        GenericThemeRejectedError: If prompt matches a generic theme or is empty.
    """
    normalized = prompt_text.lower().strip()

    if not normalized:
        raise GenericThemeRejectedError(
            "Prompt cannot be empty. Provide a specific, game-relevant concept."
        )

    if normalized in GENERIC_THEMES:
        raise GenericThemeRejectedError(
            f"Generic theme '{prompt_text}' rejected. "
            "Use specific, evidence-based concepts tied to gameplay or channel identity."
        )
