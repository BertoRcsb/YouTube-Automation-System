from typing import Protocol
from uuid import UUID

from src.domain.entities.publication import Publication


class PublicationRepository(Protocol):
    async def save(self, publication: Publication) -> None:
        """Persist a publication."""
        ...

    async def find_by_id(self, publication_id: UUID) -> Publication | None:
        """Retrieve a publication by ID."""
        ...

    async def find_by_video(self, video_id: UUID) -> Publication | None:
        """Retrieve publication for a video."""
        ...
