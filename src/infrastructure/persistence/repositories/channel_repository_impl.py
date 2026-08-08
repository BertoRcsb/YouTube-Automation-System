from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.channel import Channel
from src.domain.repositories.channel_repository import ChannelRepository
from src.infrastructure.persistence.models.channel_model import ChannelModel


class ChannelRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, channel: Channel) -> None:
        model = ChannelModel(
            id=channel.id,
            youtube_channel_id=channel.youtube_channel_id,
            name=channel.name,
            description=channel.description,
            created_at=channel.created_at,
            updated_at=channel.updated_at,
        )
        self.session.add(model)
        await self.session.flush()

    async def find_by_id(self, channel_id: UUID) -> Channel | None:
        result = await self.session.execute(
            select(ChannelModel).where(ChannelModel.id == channel_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_by_youtube_id(self, youtube_channel_id: str) -> Channel | None:
        result = await self.session.execute(
            select(ChannelModel).where(
                ChannelModel.youtube_channel_id == youtube_channel_id
            )
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_all(self) -> list[Channel]:
        result = await self.session.execute(select(ChannelModel))
        models = result.scalars().all()
        return [self._model_to_entity(m) for m in models]

    async def delete(self, channel_id: UUID) -> None:
        await self.session.execute(
            select(ChannelModel).where(ChannelModel.id == channel_id)
        )
        await self.session.flush()

    @staticmethod
    def _model_to_entity(model: ChannelModel) -> Channel:
        return Channel(
            id=model.id,
            youtube_channel_id=model.youtube_channel_id,
            name=model.name,
            description=model.description,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
