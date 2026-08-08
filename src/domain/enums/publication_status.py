from enum import StrEnum


class PublicationStatus(StrEnum):
    DRAFT = "draft"
    ANALYZED = "analyzed"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    REJECTED = "rejected"
    FAILED = "failed"
