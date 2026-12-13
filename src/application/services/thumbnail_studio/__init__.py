"""Thumbnail Studio: orchestrates CORE (real-frame) and optional AI-assisted
hero generation, compositing, fidelity checking and a scoring tournament to
produce a final 3-concept thumbnail package.
"""

from __future__ import annotations

from src.application.services.thumbnail_studio.models import (
    CandidateSpec,
    HeroSpec,
    ResearchReceipt,
    StudioCandidate,
    StudioOptions,
    StudioRequest,
    StudioResult,
)
from src.application.services.thumbnail_studio.studio import ThumbnailStudio

__all__ = [
    "CandidateSpec",
    "HeroSpec",
    "ResearchReceipt",
    "StudioCandidate",
    "StudioOptions",
    "StudioRequest",
    "StudioResult",
    "ThumbnailStudio",
]
