from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID

from src.infrastructure.persistence.models import Base


class SeoAnalysisModel(Base):
    __tablename__ = "seo_analyses"

    id = Column(PGUUID(as_uuid=True), primary_key=True, nullable=False)
    video_id = Column(PGUUID(as_uuid=True), ForeignKey("videos.id"), nullable=False, unique=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    tags = Column(JSON, nullable=False, default=list)
    keywords = Column(JSON, nullable=False, default=list)
    hashtags = Column(JSON, nullable=False, default=list)
    seo_score = Column(Float, nullable=False)
    recommendations = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "video_id": str(self.video_id),
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "keywords": self.keywords,
            "hashtags": self.hashtags,
            "seo_score": self.seo_score,
            "recommendations": self.recommendations,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
