from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from src.infrastructure.persistence.models import Base


class PublicationModel(Base):
    __tablename__ = "publications"

    id = Column(PGUUID(as_uuid=True), primary_key=True, nullable=False)
    video_id = Column(PGUUID(as_uuid=True), ForeignKey("videos.id"), nullable=False, unique=True)
    status = Column(String(50), nullable=False, default="draft")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "video_id": str(self.video_id),
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
