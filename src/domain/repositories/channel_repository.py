from typing import Protocol
from uuid import UUID

from src.domain.entities.channel import Channel


class ChannelRepository(Protocol):
    async def save(self, channel: Channel) -> None:
        """Persist a channel to storage."""
        ...

    async def find_by_id(self, channel_id: UUID) -> Channel | None:
        """Retrieve a channel by its internal ID."""
        ...

    async def find_by_youtube_id(self, youtube_channel_id: str) -> Channel | None:
        """Retrieve a channel by its YouTube ID."""
        ...

    async def find_all(self) -> list[Channel]:
        """Retrieve all channels."""
        ...

    async def delete(self, channel_id: UUID) -> None:
        """Delete a channel."""
        ...
