from typing import Protocol
from uuid import UUID

from src.domain.entities.video_asset import VideoAsset
from src.domain.enums.video_asset_type import VideoAssetType


class VideoAssetRepository(Protocol):
    async def save(self, asset: VideoAsset) -> None:
        """Persist a video asset."""
        ...

    async def find_by_id(self, asset_id: UUID) -> VideoAsset | None:
        """Retrieve an asset by ID."""
        ...

    async def find_by_video(self, video_id: UUID) -> list[VideoAsset]:
        """Retrieve all assets for a video."""
        ...

    async def find_by_video_and_type(
        self, video_id: UUID, asset_type: VideoAssetType
    ) -> list[VideoAsset]:
        """Retrieve assets of a specific type for a video."""
        ...

    async def delete(self, asset_id: UUID) -> None:
        """Delete an asset."""
        ...
