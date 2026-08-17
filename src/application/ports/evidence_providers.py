from __future__ import annotations

from typing import Any, Protocol

from src.domain.entities.evidence import EvidenceRecord


class EvidenceProvider(Protocol):
    async def collect(self, video_id: str) -> EvidenceRecord:
        ...


class SearchProvider(Protocol):
    async def search(self, query: str, *, region: str | None = None) -> list[dict[str, Any]]:
        ...


class TrendingProvider(Protocol):
    async def trending(self, *, region: str | None = None, topic: str | None = None) -> list[dict[str, Any]]:
        ...


class WebTrendProvider(Protocol):
    async def trends(self, *, query: str, region: str | None = None) -> list[dict[str, Any]]:
        ...


class YouTubeQuotaGuard(Protocol):
    def allow(self, operation: str, cost: float | None = None) -> bool:
        ...
