"""Port for fetching real YouTube Analytics metrics (CTR, impressions, retention)."""

from __future__ import annotations

from datetime import date
from typing import Protocol


class AnalyticsPort(Protocol):
    async def get_video_metrics(self, video_ids: list[str], start: date, end: date) -> list[dict]:
        ...

    async def get_traffic_sources(self, video_id: str, start: date, end: date) -> dict:
        ...

    async def get_retention(self, video_id: str) -> list[dict]:
        ...
