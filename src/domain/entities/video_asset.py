from datetime import datetime
from uuid import UUID, uuid4

from src.domain.enums.video_asset_type import VideoAssetType


class VideoAsset:
    def __init__(
        self,
        video_id: UUID,
        asset_type: VideoAssetType,
        file_path: str,
        size_bytes: int | None = None,
        id: UUID | None = None,
        created_at: datetime | None = None,
    ):
        self.id = id or uuid4()
        self.video_id = video_id
        self.asset_type = asset_type
        self.file_path = file_path
        self.size_bytes = size_bytes
        self.created_at = created_at or datetime.utcnow()

    def __eq__(self, other) -> bool:
        if isinstance(other, VideoAsset):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return f"VideoAsset(id={self.id}, video_id={self.video_id}, asset_type={self.asset_type})"
