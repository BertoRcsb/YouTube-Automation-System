from typing import Protocol
from uuid import UUID

from src.domain.entities.video import Video


class VideoRepository(Protocol):
    async def save(self, video: Video) -> None:
        """Persist a video to storage."""
        ...

    async def bulk_upsert(self, videos: list[Video]) -> None:
        """Persist multiple videos with upsert semantics."""
        ...

    async def find_by_id(self, video_id: UUID) -> Video | None:
        """Retrieve a video by its internal ID."""
        ...

    async def find_by_youtube_id(self, youtube_video_id: str) -> Video | None:
        """Retrieve a video by its YouTube ID."""
        ...

    async def find_by_channel(self, channel_id: UUID) -> list[Video]:
        """Retrieve all videos for a channel."""
        ...

    async def delete(self, video_id: UUID) -> None:
        """Delete a video."""
        ...
