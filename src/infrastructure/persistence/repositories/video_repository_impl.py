from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.video import Video
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.models.video_model import VideoModel


class VideoRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, video: Video) -> None:
        stmt = insert(VideoModel).values(
            id=video.id.value,
            channel_id=video.channel_id,
            youtube_video_id=video.youtube_video_id,
            title=video.title.value,
            description=video.description,
            source=video.source,
            game=video.game,
            duration_seconds=video.duration_seconds,
            status=video.status.value,
            created_at=video.created_at.replace(tzinfo=None)
            if video.created_at.tzinfo
            else video.created_at,
            updated_at=video.updated_at.replace(tzinfo=None)
            if video.updated_at.tzinfo
            else video.updated_at,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[VideoModel.youtube_video_id],
            set_={
                "channel_id": stmt.excluded.channel_id,
                "title": stmt.excluded.title,
                "description": stmt.excluded.description,
                "source": stmt.excluded.source,
                "game": stmt.excluded.game,
                "duration_seconds": stmt.excluded.duration_seconds,
                "status": stmt.excluded.status,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def bulk_upsert(self, videos: list[Video]) -> None:
        if not videos:
            return
        values = [
            {
                "id": video.id.value,
                "channel_id": video.channel_id,
                "youtube_video_id": video.youtube_video_id,
                "title": video.title.value,
                "description": video.description,
                "source": video.source,
                "game": video.game,
                "duration_seconds": video.duration_seconds,
                "status": video.status.value,
                "created_at": video.created_at.replace(tzinfo=None)
                if video.created_at.tzinfo
                else video.created_at,
                "updated_at": video.updated_at.replace(tzinfo=None)
                if video.updated_at.tzinfo
                else video.updated_at,
            }
            for video in videos
        ]
        stmt = insert(VideoModel).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[VideoModel.youtube_video_id],
            set_={
                "channel_id": stmt.excluded.channel_id,
                "title": stmt.excluded.title,
                "description": stmt.excluded.description,
                "source": stmt.excluded.source,
                "game": stmt.excluded.game,
                "duration_seconds": stmt.excluded.duration_seconds,
                "status": stmt.excluded.status,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def find_by_id(self, video_id: UUID) -> Video | None:
        result = await self.session.execute(select(VideoModel).where(VideoModel.id == video_id))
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
        await self.session.execute(delete(VideoModel).where(VideoModel.id == video_id))
        await self.session.flush()

    @staticmethod
    def _model_to_entity(model: VideoModel) -> Video:
        return Video(
            entity_id=model.id,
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
