from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ContentFormat(StrEnum):
    GAMEPLAY = "gameplay"
    INTERVIEW = "interview"
    PODCAST = "podcast"
    TUTORIAL = "tutorial"
    REVIEW = "review"
    VLOG = "vlog"
    EVENT = "event"
    LECTURE = "lecture"
    NEWS = "news"
    MUSIC = "music"
    ANIMATION = "animation"
    DEMONSTRATION = "demonstration"
    SHORT = "short"
    GENERAL = "general"


class EditObjective(StrEnum):
    PRESERVE = "PRESERVE"
    CONDENSE = "CONDENSE"
    HIGHLIGHT = "HIGHLIGHT"
    REPURPOSE_SHORT = "REPURPOSE_SHORT"


class ContentProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    labels: tuple[ContentFormat, ...] = (ContentFormat.GENERAL,)
    confidence: float = Field(ge=0, le=1)
    signals: tuple[str, ...] = ()
    justification: str
    language: str | None = None
    speech_detected: bool = False
    already_edited: bool = False
    override: ContentFormat | None = None


class CapabilityPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    not_applicable: tuple[str, ...] = ()
    unavailable_required: tuple[str, ...] = ()
    mode: str = "MAX"

    @property
    def can_run(self) -> bool:
        return not self.unavailable_required


class TranscriptQuality(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    status: str
    languages: tuple[str, ...] = ()
    coverage_ratio: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    repetition_ratio: float = Field(ge=0, le=1)
    invalid_character_ratio: float = Field(ge=0, le=1)


class MediaProbe(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    duration_ms: int = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0)
    has_audio: bool
    speech_detected: bool = False
    speech_density: float = Field(default=0, ge=0, le=1)
    scene_change_density: float = Field(default=0, ge=0, le=1)
    already_edited: bool = False
    language: str | None = None


class ArtifactProvenance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    artifact_id: str
    origin: str
    sha256: str
    license_status: str = "UNKNOWN"
    source_url: str | None = None
    prompt: str | None = None
    model: str | None = None


class RemoteFingerprint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    video_id: str
    observed_at: str
    fields_hash: str
    thumbnail_perceptual_hash: str | None = None


class ChangeSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    change_id: str
    base_release_id: str
    changes: tuple[dict[str, Any], ...]
    approved: bool = False


class ValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    decision: str
    reasons: tuple[str, ...] = ()
    revision_instructions: tuple[str, ...] = ()
    validator: str


class TaskAttempt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    task_id: str
    attempt: int = Field(ge=1)
    kind: str
    output_hash: str | None = None
    validation: ValidationResult


class Segment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    overlap_ms: int = Field(default=10_000, ge=0)


class SegmentManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_hash: str
    configuration_hash: str
    duration_ms: int = Field(gt=0)
    segments: tuple[Segment, ...]
    coverage_ratio: float = Field(ge=0, le=1)
    checkpoints: tuple[str, ...] = ()


class ProviderEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provider: str
    model: str | None = None
    version: str | None = None
    input_hash: str
    output_hash: str
    status: str
    cost: float = Field(default=0, ge=0)
    error: str | None = None


class SemanticEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    event_type: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: tuple[str, ...]
    uncertain: bool = False


class TimelineMap(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_duration_ms: int = Field(gt=0)
    final_duration_ms: int = Field(gt=0)
    mappings: tuple[dict[str, Any], ...]


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    release_id: str
    spec_hash: str
    video_hash: str
    metadata_hash: str
    thumbnail_hash: str
    timeline_hash: str
    evidence_hash: str
    immutable: bool = True
    run_id: str | None = None
    artifact_paths: dict[str, str] = Field(default_factory=dict)
    category_id: str = "20"
    language: str | None = None
    audio_language: str | None = None
    privacy_status: str = "private"
    publish_at: str | None = None
    source_video_id: str | None = None
    content_type: str = "video"


class ShortBatchItem(BaseModel):
    """Immutable editorial and release binding for one approved Short."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    short_id: str
    run_id: str
    file_path: str
    file_sha256: str
    source_video_id: str
    source_start_ms: int = Field(ge=0)
    source_end_ms: int = Field(gt=0)
    score: float = Field(ge=0, le=100)
    title_candidates: tuple[str, ...] = Field(min_length=3)
    selected_title: str
    description: str
    tags: tuple[str, ...]
    hashtags: tuple[str, ...] = Field(min_length=3, max_length=5)
    claim_ledger: tuple[dict[str, Any], ...]
    thumbnail_paths: tuple[str, ...] = Field(min_length=3)
    thumbnail_hashes: tuple[str, ...] = Field(min_length=3)
    pair_score: float = Field(ge=90, le=100)
    layout_mode: str
    publish_at: str
    status: str = "READY_FOR_REVIEW"


class ShortBatchManifest(BaseModel):
    """A single-review batch; it never represents permission to write remotely."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: int = 1
    batch_id: str
    timezone: str = "America/Sao_Paulo"
    items: tuple[ShortBatchItem, ...]
    reserves: tuple[ShortBatchItem, ...] = ()
    rejected_paths: tuple[str, ...] = ()
    status: str = "READY_FOR_REVIEW"
    remote_writes_authorized: bool = False
