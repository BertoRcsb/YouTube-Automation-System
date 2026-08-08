from datetime import UTC, datetime
from uuid import UUID, uuid4

from src.domain.enums.publication_status import PublicationStatus


class Publication:
    def __init__(
        self,
        video_id: UUID,
        status: PublicationStatus = PublicationStatus.DRAFT,
        entity_id: UUID | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        self.id = entity_id or uuid4()
        self.video_id = video_id
        self.status = status
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def mark_analyzed(self) -> None:
        if self.status == PublicationStatus.DRAFT:
            self.status = PublicationStatus.ANALYZED
            self.updated_at = datetime.now(UTC)

    def mark_ready_for_review(self) -> None:
        if self.status in (PublicationStatus.DRAFT, PublicationStatus.ANALYZED):
            self.status = PublicationStatus.READY_FOR_REVIEW
            self.updated_at = datetime.now(UTC)

    def approve(self) -> None:
        if self.status == PublicationStatus.READY_FOR_REVIEW:
            self.status = PublicationStatus.APPROVED
            self.updated_at = datetime.now(UTC)

    def reject(self) -> None:
        if self.status in (
            PublicationStatus.READY_FOR_REVIEW,
            PublicationStatus.APPROVED,
        ):
            self.status = PublicationStatus.REJECTED
            self.updated_at = datetime.now(UTC)

    def start_publishing(self) -> None:
        if self.status == PublicationStatus.APPROVED:
            self.status = PublicationStatus.PUBLISHING
            self.updated_at = datetime.now(UTC)

    def mark_published(self) -> None:
        if self.status == PublicationStatus.PUBLISHING:
            self.status = PublicationStatus.PUBLISHED
            self.updated_at = datetime.now(UTC)

    def mark_failed(self) -> None:
        if self.status in (PublicationStatus.PUBLISHING, PublicationStatus.APPROVED):
            self.status = PublicationStatus.FAILED
            self.updated_at = datetime.now(UTC)

    def can_publish(self) -> bool:
        return self.status == PublicationStatus.APPROVED

    def __eq__(self, other) -> bool:
        if isinstance(other, Publication):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return (
            f"Publication(id={self.id}, video_id={self.video_id}, "
            f"status={self.status})"
        )
