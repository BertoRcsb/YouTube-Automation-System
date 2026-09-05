"""Port for persisting/reading real video metric snapshots over time."""

from __future__ import annotations

from typing import Protocol


class MetricsRepositoryPort(Protocol):
    async def save_snapshots(self, snapshots: list[dict]) -> int:
        ...

    async def latest_per_video(self, channel_id: str) -> dict[str, dict]:
        ...

    async def history(self, video_id: str) -> list[dict]:
        ...
