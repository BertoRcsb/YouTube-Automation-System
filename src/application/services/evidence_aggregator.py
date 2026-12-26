from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.domain.entities.evidence import (
    EvidenceBundle,
    EvidenceRecord,
    EvidenceSource,
    EvidenceStatus,
    OptimizationLevel,
)


@dataclass(slots=True)
class CollectedEvidenceProviders:
    youtube_metadata: Any | None = None
    youtube_analytics: Any | None = None
    channel_history: Any | None = None
    youtube_search: Any | None = None
    youtube_trending: Any | None = None
    web_trend: Any | None = None
    vidiq: Any | None = None
    local_video: Any | None = None
    transcript: Any | None = None


class EvidenceAggregator:
    def __init__(self, providers: CollectedEvidenceProviders):
        self.providers = providers

    async def aggregate(
        self, video_id: str, *, requested_level: OptimizationLevel
    ) -> EvidenceBundle:
        bundle = EvidenceBundle(video_id=video_id, requested_level=requested_level)
        await self._collect(
            bundle, EvidenceSource.YOUTUBE_METADATA, self.providers.youtube_metadata
        )
        await self._collect(
            bundle, EvidenceSource.YOUTUBE_ANALYTICS, self.providers.youtube_analytics
        )
        await self._collect(bundle, EvidenceSource.CHANNEL_HISTORY, self.providers.channel_history)
        await self._collect(bundle, EvidenceSource.YOUTUBE_SEARCH, self.providers.youtube_search)
        await self._collect(
            bundle, EvidenceSource.YOUTUBE_TRENDING, self.providers.youtube_trending
        )
        await self._collect(bundle, EvidenceSource.WEB_TREND, self.providers.web_trend)
        await self._collect(bundle, EvidenceSource.VIDIQ_VIDEO_WATCH, self.providers.vidiq)
        await self._collect(bundle, EvidenceSource.LOCAL_VIDEO, self.providers.local_video)
        await self._collect(bundle, EvidenceSource.TRANSCRIPT, self.providers.transcript)
        bundle.effective_level = self._effective_level(bundle)
        if bundle.effective_level != bundle.requested_level:
            bundle.degradation_reason = "VIDIQ_UNAVAILABLE_OR_INSUFFICIENT"
        return bundle

    async def _collect(
        self, bundle: EvidenceBundle, source: EvidenceSource, provider: Any | None
    ) -> None:
        if provider is None:
            bundle.add(
                EvidenceRecord(
                    source=source, status=EvidenceStatus.UNAVAILABLE, video_id=bundle.video_id
                )
            )
            return
        try:
            record = await provider.collect(bundle.video_id)
            if record.source != source:
                record = EvidenceRecord(
                    source=source,
                    status=record.status,
                    video_id=bundle.video_id,
                    fetched_at=record.fetched_at,
                    confidence=record.confidence,
                    cost=record.cost,
                    payload=record.payload,
                    error_code=record.error_code,
                    provider=record.provider,
                    reason=record.reason,
                )
            bundle.add(record)
        except Exception as exc:  # noqa: BLE001 - evidence collection must be isolated
            bundle.add(
                EvidenceRecord(
                    source=source,
                    status=EvidenceStatus.ERROR,
                    video_id=bundle.video_id,
                    error_code=type(exc).__name__,
                    reason=str(exc),
                )
            )

    @staticmethod
    def _effective_level(bundle: EvidenceBundle) -> OptimizationLevel:
        video_watch = bundle.by_source(EvidenceSource.VIDIQ_VIDEO_WATCH)
        if video_watch and video_watch.status == EvidenceStatus.AVAILABLE:
            return OptimizationLevel.MAX
        search = bundle.by_source(EvidenceSource.YOUTUBE_SEARCH)
        trending = bundle.by_source(EvidenceSource.YOUTUBE_TRENDING)
        if any(
            record and record.status == EvidenceStatus.AVAILABLE for record in (search, trending)
        ):
            return OptimizationLevel.MULTI_SOURCE
        return OptimizationLevel.RECOVERY
