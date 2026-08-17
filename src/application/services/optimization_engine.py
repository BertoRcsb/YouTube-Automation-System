from __future__ import annotations

from dataclasses import dataclass

from src.domain.entities.evidence import EvidenceBundle, EvidenceSource, OptimizationLevel


@dataclass(slots=True)
class OptimizationResult:
    requested_level: OptimizationLevel
    effective_level: OptimizationLevel
    degradation_reason: str | None
    title: str
    description: str
    tags: list[str]


class OptimizationEngine:
    def optimize(self, bundle: EvidenceBundle) -> OptimizationResult:
        title = "Autonomous YouTube optimization"
        description = "Evidence-first optimization built from available sources."
        tags = ["youtube", "optimization", "evidence"]
        if bundle.by_source(EvidenceSource.VIDIQ_VIDEO_WATCH):
            title = "MAX optimization from watched content"
            tags.append("vidiq")
        elif bundle.by_source(EvidenceSource.YOUTUBE_SEARCH) or bundle.by_source(EvidenceSource.YOUTUBE_TRENDING):
            title = "Multi-source optimization from search and trends"
        return OptimizationResult(
            requested_level=bundle.requested_level,
            effective_level=bundle.effective_level,
            degradation_reason=bundle.degradation_reason,
            title=title,
            description=description,
            tags=tags,
        )
