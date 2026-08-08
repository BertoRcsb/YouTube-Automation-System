from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from src.infrastructure.persistence.models import Base


class VideoAssetModel(Base):
    __tablename__ = "video_assets"

    id = Column(PGUUID(as_uuid=True), primary_key=True, nullable=False)
    video_id = Column(PGUUID(as_uuid=True), ForeignKey("videos.id"), nullable=False)
    asset_type = Column(String(50), nullable=False)
    file_path = Column(String(500), nullable=False)
    size_bytes = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "video_id": str(self.video_id),
            "asset_type": self.asset_type,
            "file_path": self.file_path,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
