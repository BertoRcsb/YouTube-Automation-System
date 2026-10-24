from __future__ import annotations

from pydantic import BaseModel, Field


class WorkflowConfig(BaseModel):
    thumbnail_concept_min_score: int = Field(default=80, ge=0, le=100)
    thumbnail_ready_score: int = Field(default=85, ge=0, le=100)
    thumbnail_delivery_score: int = Field(default=90, ge=0, le=100)
    default_retry_count: int = Field(default=3, ge=0)
    semantic_revision_count: int = Field(default=3, ge=0)
    independent_alternative_count: int = Field(default=2, ge=0)
    max_segment_concurrency: int = Field(default=4, ge=1)
    max_ai_concurrency: int = Field(default=4, ge=1)
    dry_run: bool = True
    default_quality_audit_score: int = Field(default=85, ge=0, le=100)
    analytics_periods: tuple[str, ...] = ("1h", "6h", "24h", "72h", "7d", "28d")


DEFAULT_WORKFLOW_CONFIG = WorkflowConfig()
