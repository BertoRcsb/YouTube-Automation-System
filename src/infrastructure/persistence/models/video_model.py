from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from src.infrastructure.persistence.models import Base


class VideoModel(Base):
    __tablename__ = "videos"

    id = Column(PGUUID(as_uuid=True), primary_key=True, nullable=False)
    channel_id = Column(PGUUID(as_uuid=True), ForeignKey("channels.id"), nullable=False)
    youtube_video_id = Column(String(255), unique=True, nullable=False, index=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    source = Column(String(50), nullable=False, default="youtube")
    game = Column(String(100), nullable=True)
    duration_seconds = Column(Float, nullable=True)
    status = Column(String(50), nullable=False, default="imported")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "channel_id": str(self.channel_id),
            "youtube_video_id": self.youtube_video_id,
            "title": self.title,
            "description": self.description,
            "source": self.source,
            "game": self.game,
            "duration_seconds": self.duration_seconds,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
