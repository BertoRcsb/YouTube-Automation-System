from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.persistence.models import Base


class RenderedVideoAssetModel(Base):
    __tablename__ = "rendered_video_assets"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    video_id: Mapped[UUID] = mapped_column(ForeignKey("videos.id"))
    file_path: Mapped[str] = mapped_column(String, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(nullable=False)
    width: Mapped[int] = mapped_column(nullable=False)
    height: Mapped[int] = mapped_column(nullable=False)
    codec_video: Mapped[str] = mapped_column(String, nullable=False)
    codec_audio: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "video_id": str(self.video_id),
            "file_path": self.file_path,
            "duration_seconds": self.duration_seconds,
            "width": self.width,
            "height": self.height,
            "codec_video": self.codec_video,
            "codec_audio": self.codec_audio,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
