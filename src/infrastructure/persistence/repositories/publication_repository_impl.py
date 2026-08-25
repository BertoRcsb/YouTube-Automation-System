import inspect
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.publication import Publication
from src.domain.enums.publication_status import PublicationStatus
from src.infrastructure.persistence.models.publication_model import PublicationModel


class PublicationRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, publication: Publication) -> None:
        model = PublicationModel(
            id=publication.id,
            video_id=publication.video_id,
            status=publication.status.value,
            created_at=publication.created_at,
            updated_at=publication.updated_at,
        )
        result = cast(Any, self.session).add(model)
        if inspect.isawaitable(result):
            await result
        await self.session.flush()

    async def find_by_id(self, publication_id: UUID) -> Publication | None:
        result = await self.session.execute(
            select(PublicationModel).where(PublicationModel.id == publication_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_by_video(self, video_id: UUID) -> Publication | None:
        result = await self.session.execute(
            select(PublicationModel).where(PublicationModel.video_id == video_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    @staticmethod
    def _model_to_entity(model: PublicationModel) -> Publication:
        return Publication(
            entity_id=model.id,
            video_id=model.video_id,
            status=PublicationStatus(model.status),
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
