from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class EvidenceStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    EMPTY = "EMPTY"
    UNAVAILABLE = "UNAVAILABLE"
    BLOCKED_PROVIDER = "BLOCKED_PROVIDER"
    ERROR = "ERROR"


class EvidenceSource(StrEnum):
    YOUTUBE_METADATA = "YOUTUBE_METADATA"
    YOUTUBE_ANALYTICS = "YOUTUBE_ANALYTICS"
    CHANNEL_HISTORY = "CHANNEL_HISTORY"
    YOUTUBE_SEARCH = "YOUTUBE_SEARCH"
    YOUTUBE_TRENDING = "YOUTUBE_TRENDING"
    LOCAL_VIDEO = "LOCAL_VIDEO"
    TRANSCRIPT = "TRANSCRIPT"
    VIDIQ_VIDEO_WATCH = "VIDIQ_VIDEO_WATCH"
    VIDIQ_KEYWORD = "VIDIQ_KEYWORD"
    VIDIQ_TREND = "VIDIQ_TREND"
    VIDIQ_OUTLIER = "VIDIQ_OUTLIER"
    VIDIQ_SIMILAR = "VIDIQ_SIMILAR"
    VIDIQ_THUMBNAIL = "VIDIQ_THUMBNAIL"
    WEB_TREND = "WEB_TREND"
    HUMAN_PROVIDED = "HUMAN_PROVIDED"


class OptimizationLevel(StrEnum):
    RECOVERY = "RECOVERY"
    MULTI_SOURCE = "MULTI_SOURCE"
    MAX = "MAX"


@dataclass(slots=True)
class EvidenceRecord:
    source: EvidenceSource
    status: EvidenceStatus
    video_id: str
    fetched_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    confidence: float | None = None
    cost: float | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    provider: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class EvidenceBundle:
    video_id: str
    records: list[EvidenceRecord] = field(default_factory=list)
    requested_level: OptimizationLevel = OptimizationLevel.MULTI_SOURCE
    effective_level: OptimizationLevel = OptimizationLevel.RECOVERY
    degradation_reason: str | None = None

    def add(self, record: EvidenceRecord) -> None:
        self.records.append(record)

    @property
    def confidence(self) -> float:
        available = [record.confidence for record in self.records if record.confidence is not None]
        if not available:
            return 0.0
        return sum(available) / len(available)

    def by_source(self, source: EvidenceSource) -> EvidenceRecord | None:
        for record in self.records:
            if record.source == source:
                return record
        return None
