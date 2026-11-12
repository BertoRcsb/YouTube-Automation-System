"""Claim trace validator for ensuring metadata claims have traceable evidence.

Implements T03 requirement: "Ligar toda afirmação de metadata à evidência e timestamp"
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Sequence


EvidenceKind = Literal["video_frame", "transcript", "analytics", "external_research"]


@dataclass(frozen=True)
class EvidenceRef:
    """Reference to evidence supporting a metadata claim.

    Attributes:
        kind: Type of evidence (video_frame, transcript, analytics, external_research)
        ref_id: Non-empty identifier for the evidence
        observed_at: Timezone-aware datetime when evidence was observed

    Raises:
        ValueError: If ref_id is empty or observed_at is not timezone-aware
    """
    kind: EvidenceKind
    ref_id: str
    observed_at: datetime

    def __post_init__(self) -> None:
        if not self.ref_id:
            raise ValueError("EvidenceRef.ref_id must not be empty")
        if self.observed_at.tzinfo is None:
            raise ValueError(
                "EvidenceRef.observed_at must be timezone-aware; got naive datetime"
            )


@dataclass(frozen=True)
class MetadataClaim:
    """A claim made in metadata (title, description, thumbnail, etc).

    Attributes:
        field_name: The metadata field name (e.g., "title", "description", "thumbnail_prompt")
        claim_text: The claim text, must be non-empty
        evidence_refs: Tuple of EvidenceRef objects supporting the claim

    Raises:
        ValueError: If claim_text is empty
    """
    field_name: str
    claim_text: str
    evidence_refs: tuple["EvidenceRef", ...]

    def __post_init__(self) -> None:
        if not self.claim_text:
            raise ValueError("MetadataClaim.claim_text must not be empty")


class UnsupportedClaimError(ValueError):
    """Raised when a metadata claim lacks required evidence."""
    pass


def validate_claim(claim: MetadataClaim) -> MetadataClaim:
    """Validate a single metadata claim.

    A valid claim must have at least one evidence reference, and all
    evidence references must have non-empty ref_ids (enforced by EvidenceRef.__post_init__).

    Args:
        claim: The claim to validate

    Returns:
        The claim unchanged if valid

    Raises:
        UnsupportedClaimError: If evidence_refs is empty or any ref_id is empty
    """
    if not claim.evidence_refs:
        raise UnsupportedClaimError(
            f"Claim for field '{claim.field_name}' has no evidence references"
        )

    # Check for empty ref_ids (double-check, should be prevented by EvidenceRef.__post_init__)
    for evidence_ref in claim.evidence_refs:
        if not evidence_ref.ref_id:
            raise UnsupportedClaimError(
                f"Claim for field '{claim.field_name}' has evidence with empty ref_id"
            )

    return claim


def validate_claims_batch(claims: Sequence[MetadataClaim]) -> list[MetadataClaim]:
    """Validate a batch of metadata claims.

    Implements fail-closed semantics: if ANY claim in the batch is invalid,
    raises an error with all failed field names. Does not return partially
    valid batches.

    Args:
        claims: Sequence of claims to validate

    Returns:
        List of all valid claims if all pass validation

    Raises:
        UnsupportedClaimError: If any claim fails validation, with all failed
                              field names aggregated in the error message
    """
    failed_fields = []

    for claim in claims:
        try:
            validate_claim(claim)
        except UnsupportedClaimError:
            failed_fields.append(claim.field_name)

    if failed_fields:
        raise UnsupportedClaimError(
            f"Batch validation failed for fields: {', '.join(failed_fields)}"
        )

    return list(claims)
