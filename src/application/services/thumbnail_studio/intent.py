"""ThumbnailIntent: transient contract for prompt artifacts and generation directives.

This module defines the ThumbnailIntent dataclass for capturing generation parameters,
frame references, visual identity, and researched patterns. Per design rule T06,
prompt and frame_refs are transitional (redacted after execution); essential patterns
and hashes are retained.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


class InvalidThumbnailIntentError(ValueError):
    """Raised when ThumbnailIntent invariants are violated."""

    pass


@dataclass(frozen=True)
class ThumbnailIntent:
    """Transient intent for thumbnail generation with prompt, identity, and patterns.

    Attributes:
        prompt: Generation prompt (non-empty, required).
        negative_prompt: Negative prompt (optional, default "").
        frame_refs: Tuple of frame references/timestamps (e.g., "00:12:34").
            Must be non-empty; at least one real frame is required.
        source_hashes: SHA256 hashes of images/frames used as sources.
        visual_identity_refs: References to channel visual identity (logo, palette, etc).
        researched_patterns: Tuple of StrongPattern IDs used as inspiration.
        provider: Image provider name (non-empty, required).
        model: Model identifier (non-empty, required).
        seed: Optional random seed for reproducibility.
        transformations: Tuple of transformation directives (e.g., "crop_16_9").
        created_at: Timezone-aware datetime of intent creation.

    Invariants:
        - prompt must be non-empty.
        - frame_refs must be non-empty (at least one real frame).
        - provider and model must be non-empty.
        - created_at must be timezone-aware.
    """

    prompt: str
    frame_refs: tuple[str, ...]
    provider: str
    model: str
    negative_prompt: str = ""
    source_hashes: tuple[str, ...] = ()
    visual_identity_refs: tuple[str, ...] = ()
    researched_patterns: tuple[str, ...] = ()
    seed: int | None = None
    transformations: tuple[str, ...] = ()
    created_at: datetime = None  # type: ignore

    def __post_init__(self) -> None:
        """Validate ThumbnailIntent invariants."""
        if not self.prompt or not self.prompt.strip():
            raise InvalidThumbnailIntentError("prompt must be non-empty")

        if not self.frame_refs or len(self.frame_refs) == 0:
            raise InvalidThumbnailIntentError(
                "frame_refs must be non-empty; at least one real frame is required"
            )

        if not self.provider or not self.provider.strip():
            raise InvalidThumbnailIntentError("provider must be non-empty")

        if not self.model or not self.model.strip():
            raise InvalidThumbnailIntentError("model must be non-empty")

        if self.created_at is None:
            raise InvalidThumbnailIntentError("created_at is required")

        if self.created_at.tzinfo is None:
            raise InvalidThumbnailIntentError("created_at must be timezone-aware")


def redact_for_retention(intent: ThumbnailIntent) -> dict[str, Any]:
    """Redact transient data from ThumbnailIntent, retaining essential patterns.

    Per T06 rule: "Apagar prompt e referências transitórias ao terminar, retendo somente
    padrões/hashes necessários."

    Removes:
        - prompt
        - negative_prompt
        - frame_refs

    Retains:
        - source_hashes
        - researched_patterns
        - provider
        - model
        - seed
        - created_at (as ISO format string)

    Args:
        intent: ThumbnailIntent to redact.

    Returns:
        Dictionary containing only retention-worthy fields.
    """
    return {
        "source_hashes": intent.source_hashes,
        "researched_patterns": intent.researched_patterns,
        "provider": intent.provider,
        "model": intent.model,
        "seed": intent.seed,
        "created_at": intent.created_at.isoformat(),
    }
