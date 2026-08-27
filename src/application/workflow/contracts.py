from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from src.domain.enums.agent_task_status import AgentTaskStatus
from src.domain.enums.workflow_state import WorkflowState


class EvidenceSourceType(StrEnum):
    VIDIQ = "VIDIQ"
    YOUTUBE = "YOUTUBE"
    YOUTUBE_ANALYTICS = "YOUTUBE_ANALYTICS"
    WEB = "WEB"
    VIDEO_FRAME = "VIDEO_FRAME"
    VIDEO_AUDIO = "VIDEO_AUDIO"
    TRANSCRIPT = "TRANSCRIPT"
    CHANNEL_HISTORY = "CHANNEL_HISTORY"
    EXPERIMENT_HISTORY = "EXPERIMENT_HISTORY"
    SYSTEM_METRIC = "SYSTEM_METRIC"


class AgentTaskInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    video_id: str
    agent_name: str
    task_type: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    previous_artifact_ids: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    attempt: int = 1


class AgentTaskResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: AgentTaskStatus
    confidence: float = 0.0
    artifact_type: str | None = None
    artifact_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    recommended_action: str | None = None


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: str = Field(default_factory=lambda: str(uuid4()))
    source_type: EvidenceSourceType
    source_name: str
    source_reference: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    data: dict[str, Any] = Field(default_factory=dict)
    relevance_score: float = 0.0


class WorkflowArtifact(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact_id: str = Field(default_factory=lambda: str(uuid4()))
    run_id: str
    video_id: str
    version: int = 1
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    schema_version: str = "1.0"
    source_agent: str
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: tuple[str, ...] = Field(default_factory=tuple)
    artifact_type: str = "WORKFLOW_ARTIFACT"


class VideoMap(WorkflowArtifact):
    artifact_type: Literal["VIDEO_MAP"] = "VIDEO_MAP"


class ResearchReport(WorkflowArtifact):
    artifact_type: Literal["RESEARCH_REPORT"] = "RESEARCH_REPORT"


class CompetitorReport(WorkflowArtifact):
    artifact_type: Literal["COMPETITOR_REPORT"] = "COMPETITOR_REPORT"


class ContentStrategy(WorkflowArtifact):
    artifact_type: Literal["CONTENT_STRATEGY"] = "CONTENT_STRATEGY"


class EditPlanArtifact(WorkflowArtifact):
    artifact_type: Literal["EDIT_PLAN"] = "EDIT_PLAN"


class SEOPlan(WorkflowArtifact):
    artifact_type: Literal["SEO_PLAN"] = "SEO_PLAN"


class ThumbnailResearch(WorkflowArtifact):
    artifact_type: Literal["THUMBNAIL_RESEARCH"] = "THUMBNAIL_RESEARCH"


class ThumbnailConceptSet(WorkflowArtifact):
    artifact_type: Literal["THUMBNAIL_CONCEPTS"] = "THUMBNAIL_CONCEPTS"


class ThumbnailCandidateSet(WorkflowArtifact):
    artifact_type: Literal["THUMBNAIL_CANDIDATES"] = "THUMBNAIL_CANDIDATES"


class ThumbnailEvaluation(WorkflowArtifact):
    artifact_type: Literal["THUMBNAIL_EVALUATION"] = "THUMBNAIL_EVALUATION"


class ShortsPlan(WorkflowArtifact):
    artifact_type: Literal["SHORTS_PLAN"] = "SHORTS_PLAN"


class QualityAudit(WorkflowArtifact):
    artifact_type: Literal["QUALITY_AUDIT"] = "QUALITY_AUDIT"


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    approval_id: str = Field(default_factory=lambda: str(uuid4()))
    run_id: str
    video_id: str
    approved_by: str
    approved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    approved_artifact_ids: tuple[str, ...] = Field(default_factory=tuple)
    manifest_hash: str
    notes: str | None = None


class PublicationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    publication_id: str = Field(default_factory=lambda: str(uuid4()))
    run_id: str
    video_id: str
    youtube_video_id: str | None = None
    publication_timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    title: str
    description: str
    thumbnail: str | None = None
    visibility: str
    playlist: str | None = None
    status: str


class PerformanceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str = Field(default_factory=lambda: str(uuid4()))
    run_id: str
    video_id: str
    period_label: str
    collected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metrics: dict[str, Any] = Field(default_factory=dict)


class LearningReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    learning_id: str = Field(default_factory=lambda: str(uuid4()))
    run_id: str
    video_id: str
    hypothesis: str
    expected_effect: str
    observed_metrics: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 0.0
    result: Literal["SUPPORTED", "REJECTED", "INCONCLUSIVE"]
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RemotePublicationDraft(BaseModel):
    model_config = ConfigDict(frozen=False, extra="forbid")

    video_id: str
    youtube_video_id: str | None = None
    privacy: str = "private"
    processing_status: str = "PENDING"  # PENDING, UPLOADING, UPLOADED, PROCESSING, READY
    metadata_apply_status: str = "PENDING"  # PENDING, APPLYING, APPLIED, FAILED
    thumbnail_apply_status: str = "PENDING"  # PENDING, APPLYING, APPLIED, FAILED
    verification_status: str = "SKIPPED"  # SKIPPED, VERIFYING, VERIFIED, VERIFICATION_FAILED, VERIFICATION_ERROR (FIX 13-14)
    rollback_status: str = "NOT_REQUIRED"  # NOT_REQUIRED, ROLLBACK_ATTEMPTED, ERROR (FIX 13-14)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata_error: str | None = None
    thumbnail_error: str | None = None
    verification_error: str | None = None  # FIX 13-14


class WorkflowRunRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str = Field(default_factory=lambda: str(uuid4()))
    video_id: str
    youtube_video_id: str
    current_state: WorkflowState = WorkflowState.INGESTED
    state_version: int = 1
    status: str = "ACTIVE"
    attempt: int = 1
    blocking_reason: str | None = None
    last_error: str | None = None
    lock_token: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    context: dict[str, Any] = Field(default_factory=dict)

