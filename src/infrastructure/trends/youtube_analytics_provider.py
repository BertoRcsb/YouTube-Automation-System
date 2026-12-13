"""YouTube Analytics evidence provider for market research evidence collection."""

from __future__ import annotations

import datetime as _dt

import structlog

from src.domain.entities.evidence import EvidenceRecord, EvidenceSource, EvidenceStatus

logger = structlog.get_logger(__name__)


def _is_scope_error(exc: Exception) -> bool:
    """Detect a 401/403 (missing analytics scope) from a googleapiclient HttpError-like
    exception by inspecting .resp.status, without importing googleapiclient directly
    (keeps this module importable/testable without the real dependency shape)."""
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    return status in (401, 403)


class YouTubeAnalyticsEvidenceProvider:
    """EvidenceAggregator-compatible provider wrapping YouTubeAnalyticsClient to surface
    the channel's own search terms, traffic sources, device split, and the target
    video's own recent performance as research evidence.
    """

    def __init__(self, analytics_client, youtube_client=None, *, days: int = 90):
        self.analytics_client = analytics_client
        self.youtube_client = youtube_client
        self.days = days

    async def collect(self, video_id: str) -> EvidenceRecord:
        """Collect YouTube Analytics evidence for the given video / channel context."""
        end = _dt.date.today()
        start = end - _dt.timedelta(days=self.days)

        search_terms: list[dict] = []
        traffic_sources: list[dict] = []
        device_types: list[dict] = []
        recent_videos_raw: list[dict] = []

        try:
            search_terms = await self.analytics_client.get_search_terms(start, end)
        except Exception as exc:
            if _is_scope_error(exc):
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_ANALYTICS,
                    status=EvidenceStatus.UNAVAILABLE,
                    video_id=video_id,
                    reason="ANALYTICS_SCOPE_MISSING",
                    provider="YouTubeAnalyticsEvidenceProvider",
                )
            logger.warning(
                "youtube_analytics_provider_search_terms_failed",
                error=str(exc)[:200],
                video_id=video_id,
            )

        try:
            traffic_sources = await self.analytics_client.get_channel_traffic_sources(start, end)
        except Exception as exc:
            if _is_scope_error(exc):
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_ANALYTICS,
                    status=EvidenceStatus.UNAVAILABLE,
                    video_id=video_id,
                    reason="ANALYTICS_SCOPE_MISSING",
                    provider="YouTubeAnalyticsEvidenceProvider",
                )
            logger.warning(
                "youtube_analytics_provider_traffic_sources_failed",
                error=str(exc)[:200],
                video_id=video_id,
            )

        try:
            device_types = await self.analytics_client.get_device_types(start, end)
        except Exception as exc:
            if _is_scope_error(exc):
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_ANALYTICS,
                    status=EvidenceStatus.UNAVAILABLE,
                    video_id=video_id,
                    reason="ANALYTICS_SCOPE_MISSING",
                    provider="YouTubeAnalyticsEvidenceProvider",
                )
            logger.warning(
                "youtube_analytics_provider_device_types_failed",
                error=str(exc)[:200],
                video_id=video_id,
            )

        try:
            recent_videos_raw = await self.analytics_client.get_recent_video_performance(
                [video_id], start, end
            )
        except Exception as exc:
            if _is_scope_error(exc):
                return EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_ANALYTICS,
                    status=EvidenceStatus.UNAVAILABLE,
                    video_id=video_id,
                    reason="ANALYTICS_SCOPE_MISSING",
                    provider="YouTubeAnalyticsEvidenceProvider",
                )
            logger.warning(
                "youtube_analytics_provider_recent_performance_failed",
                error=str(exc)[:200],
                video_id=video_id,
            )

        recent_videos = [
            {
                "video_id": row.get("video", video_id),
                "views": row.get("views"),
                "estimatedMinutesWatched": row.get("estimatedMinutesWatched"),
                "averageViewDuration": row.get("averageViewDuration"),
                "averageViewPercentage": row.get("averageViewPercentage"),
                "impressionsClickThroughRate": row.get("impressionsClickThroughRate"),
                "subscribersGained": row.get("subscribersGained"),
            }
            for row in recent_videos_raw
        ]

        payload = {
            "provider": "YouTubeAnalyticsEvidenceProvider",
            "fetched_at": _dt.datetime.now(_dt.UTC).isoformat(),
            "search_terms": search_terms,
            "traffic_sources": traffic_sources,
            "device_types": device_types,
            "recent_videos": recent_videos,
            "window_days": self.days,
        }

        if not search_terms and not recent_videos:
            return EvidenceRecord(
                source=EvidenceSource.YOUTUBE_ANALYTICS,
                status=EvidenceStatus.EMPTY,
                video_id=video_id,
                payload=payload,
                confidence=0.0,
                provider="YouTubeAnalyticsEvidenceProvider",
            )

        return EvidenceRecord(
            source=EvidenceSource.YOUTUBE_ANALYTICS,
            status=EvidenceStatus.AVAILABLE,
            video_id=video_id,
            payload=payload,
            confidence=0.85,
            provider="YouTubeAnalyticsEvidenceProvider",
        )
