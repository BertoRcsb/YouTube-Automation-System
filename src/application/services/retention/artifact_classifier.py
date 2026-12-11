"""
Artifact classifier for retention policy: classify artifacts as DURABLE or TRANSIENT.

Rules (T09):
- DURABLE: patterns, facts, metrics, hashes, normalized authorization, receipts
- TRANSIENT: prompts, raw responses, frames, renders, caches, checkpoints, logs
- Fail-closed: UnclassifiedArtifactError on unknown artifacts (never assume durable)
"""

from typing import Literal

ArtifactCategory = Literal["DURABLE", "TRANSIENT"]

DURABLE_KEYWORDS = {
    "pattern",
    "strong_pattern",
    "fact",
    "metric",
    "hash",
    "owner_order_normalized",
    "receipt",
    "publication_receipt",
}

TRANSIENT_KEYWORDS = {
    "prompt",
    "raw_response",
    "frame",
    "render",
    "cache",
    "checkpoint",
    "log",
    "stack_trace",
    "instruction",
}


class UnclassifiedArtifactError(ValueError):
    """Raised when an artifact cannot be classified as DURABLE or TRANSIENT."""

    pass


def classify_artifact(
    *, logical_name: str, path: str | None = None
) -> ArtifactCategory:
    """
    Classify an artifact as DURABLE or TRANSIENT.

    Args:
        logical_name: Logical name or description of the artifact (required).
        path: Optional file path of the artifact.

    Returns:
        ArtifactCategory: "DURABLE" or "TRANSIENT"

    Raises:
        UnclassifiedArtifactError: If the artifact cannot be classified.

    Logic:
        1. Normalize logical_name (lowercase, replace spaces/hyphens with underscore)
        2. Normalize path if provided (lowercase)
        3. Check TRANSIENT_KEYWORDS first (fail-closed: cache beats pattern)
        4. Then check DURABLE_KEYWORDS
        5. If no match: raise UnclassifiedArtifactError
    """
    # Normalize logical_name
    normalized_name = logical_name.lower().replace(" ", "_").replace("-", "_")

    # Normalize path if provided
    normalized_path = ""
    if path:
        normalized_path = path.lower().replace(" ", "_").replace("-", "_")

    # Check TRANSIENT_KEYWORDS first (fail-closed priority)
    for keyword in TRANSIENT_KEYWORDS:
        if keyword in normalized_name or keyword in normalized_path:
            return "TRANSIENT"

    # Check DURABLE_KEYWORDS
    for keyword in DURABLE_KEYWORDS:
        if keyword in normalized_name or keyword in normalized_path:
            return "DURABLE"

    # No match: fail-closed
    raise UnclassifiedArtifactError(
        f"Cannot classify artifact: logical_name={logical_name!r}, path={path!r}"
    )
