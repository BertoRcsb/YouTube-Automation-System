from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.video_asset import VideoAsset
from src.domain.enums.video_asset_type import VideoAssetType
from src.domain.repositories.video_asset_repository import VideoAssetRepository
from src.infrastructure.persistence.models.video_asset_model import VideoAssetModel


class VideoAssetRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, asset: VideoAsset) -> None:
        model = VideoAssetModel(
            id=asset.id,
            video_id=asset.video_id,
            asset_type=asset.asset_type.value,
            file_path=asset.file_path,
            size_bytes=asset.size_bytes,
            created_at=asset.created_at,
        )
        self.session.add(model)
        await self.session.flush()

    async def find_by_id(self, asset_id: UUID) -> VideoAsset | None:
        result = await self.session.execute(
            select(VideoAssetModel).where(VideoAssetModel.id == asset_id)
        )
        model = result.scalar_one_or_none()
        return self._model_to_entity(model) if model else None

    async def find_by_video(self, video_id: UUID) -> list[VideoAsset]:
        result = await self.session.execute(
            select(VideoAssetModel).where(VideoAssetModel.video_id == video_id)
        )
        models = result.scalars().all()
        return [self._model_to_entity(m) for m in models]

    async def find_by_video_and_type(
        self, video_id: UUID, asset_type: VideoAssetType
    ) -> list[VideoAsset]:
        result = await self.session.execute(
            select(VideoAssetModel).where(
                VideoAssetModel.video_id == video_id,
                VideoAssetModel.asset_type == asset_type.value,
            )
        )
        models = result.scalars().all()
        return [self._model_to_entity(m) for m in models]

    async def delete(self, asset_id: UUID) -> None:
        await self.session.execute(
            select(VideoAssetModel).where(VideoAssetModel.id == asset_id)
        )
        await self.session.flush()

    @staticmethod
    def _model_to_entity(model: VideoAssetModel) -> VideoAsset:
        return VideoAsset(
            id=model.id,
            video_id=model.video_id,
            asset_type=VideoAssetType(model.asset_type),
            file_path=model.file_path,
            size_bytes=model.size_bytes,
            created_at=model.created_at,
        )
