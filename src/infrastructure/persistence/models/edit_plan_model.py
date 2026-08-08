from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from src.infrastructure.persistence.models import Base


class EditPlanModel(Base):
    __tablename__ = "edit_plans"

    id = Column(PGUUID(as_uuid=True), primary_key=True, nullable=False)
    video_id = Column(PGUUID(as_uuid=True), ForeignKey("videos.id"), nullable=False, unique=True)
    segments_data = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "video_id": str(self.video_id),
            "segments_data": self.segments_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
