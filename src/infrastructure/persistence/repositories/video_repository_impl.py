from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.video import Video
from src.domain.repositories.video_repository import VideoRepository
from src.domain.value_objects.title import Title
from src.domain.value_objects.video_id import VideoId
from src.infrastructure.persistence.models.video_model import VideoModel


class VideoRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, video: Video) -> None:
        model = VideoModel(
            id=video.id.value,
            channel_id=video.channel_id,
            youtube_video_id=video.youtube_video_id,
            title=video.title.value,
            description=video.description,
            source=video.source,
            game=video.game,
            duration_seconds=video.duration_seconds,
            status=video.status.value,
            created_at=video.created_at,
            updated_at=video.updated_at,
        )
        self.session.add(model)
        await self.session.flush()

    async def find_by_id(self, video_id: UUID) -> Video | None:
        result = await self.session.execute(
            select(VideoModel).where(VideoModel.id == video_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_by_youtube_id(self, youtube_video_id: str) -> Video | None:
        result = await self.session.execute(
            select(VideoModel).where(VideoModel.youtube_video_id == youtube_video_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_by_channel(self, channel_id: UUID) -> list[Video]:
        result = await self.session.execute(
            select(VideoModel).where(VideoModel.channel_id == channel_id)
        )
        models = result.scalars().all()
        return [self._model_to_entity(m) for m in models]

    async def delete(self, video_id: UUID) -> None:
        await self.session.execute(
            select(VideoModel).where(VideoModel.id == video_id)
        )
        await self.session.flush()

    @staticmethod
    def _model_to_entity(model: VideoModel) -> Video:
        return Video(
            id=model.id,
            channel_id=model.channel_id,
            youtube_video_id=model.youtube_video_id,
            title=Title(model.title),
            description=model.description,
            source=model.source,
            game=model.game,
            duration_seconds=model.duration_seconds,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
