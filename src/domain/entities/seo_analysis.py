from datetime import UTC, datetime
from uuid import UUID, uuid4

from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.title import Title


class SeoAnalysis:
    def __init__(
        self,
        video_id: UUID,
        title: Title,
        description: str,
        tags: Tags,
        keywords: list[str],
        seo_score: SeoScore,
        entity_id: UUID | None = None,
        recommendations: list[str] | None = None,
        hashtags: list[str] | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        self.id = entity_id or uuid4()
        self.video_id = video_id
        self.title = title
        self.description = description
        self.tags = tags
        self.keywords = keywords or []
        self.hashtags = hashtags or []
        self.seo_score = seo_score
        self.recommendations = recommendations or []
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def update_score(self, new_score: SeoScore) -> None:
        self.seo_score = new_score
        self.updated_at = datetime.now(UTC)

    def add_recommendation(self, recommendation: str) -> None:
        if recommendation not in self.recommendations:
            self.recommendations.append(recommendation)
            self.updated_at = datetime.now(UTC)

    def __eq__(self, other) -> bool:
        if isinstance(other, SeoAnalysis):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return (
            f"SeoAnalysis(id={self.id}, video_id={self.video_id}, "
            f"score={self.seo_score})"
        )
