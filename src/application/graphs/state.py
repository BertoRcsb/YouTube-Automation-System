"""LangGraph workflow state definition with TypedDict and reducers.

This module defines the RunState as a TypedDict with Annotated fields
that use operator.add for list reduction. This design:

1. Avoids Pydantic at the root (JSON round-trip issues with tuple->list)
2. Ensures type safety via TypedDict
3. Supports automatic merging of concurrent node outputs via reducers
4. Enforces lean payloads (paths and hashes only, no bytes or large blobs)

All payload data is stored in artifact_refs by ID/SHA256, and accessed
separately via the artifact repository.
"""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict


class ArtifactRef(TypedDict):
    """Lean reference to an artifact in persistent storage.

    Artifacts are stored in workflow_artifacts table and accessed by ID.
    The state carries only the reference, not the payload.
    """

    artifact_id: str
    artifact_type: str  # VIDEO_MAP, RESEARCH_REPORT, etc.
    version: int
    sha256: str  # Content hash for cache invalidation


class AuditEntry(TypedDict):
    """Audit trail entry for workflow events.

    Tracks state transitions, decisions, and system events with timestamps
    and optional detail payloads. Used for debugging and compliance.
    """

    at: str  # ISO 8601 datetime string
    node: str  # Node name that triggered this entry
    event: str  # e.g., 'STARTED', 'BLOCKED', 'RETRY', 'APPROVED'
    detail: str | None  # Optional details (error message, approval reason, etc.)


class ProviderCall(TypedDict):
    """Record of an LLM or external provider call.

    Tracked for budget accounting, latency monitoring, and audit.
    All calls are logged synchronously with their duration and token usage.
    """

    provider: str  # e.g., 'anthropic', 'openai'
    model: str  # e.g., 'claude-opus-4-1-20250805'
    input_tokens: int | None
    output_tokens: int | None
    usd: float  # Cost of the call
    category: str  # e.g., 'thumbnail_research', 'seo_optimization'


class ApprovalRef(TypedDict):
    """Reference to a human approval decision.

    Captures who approved what, when, and the manifest they approved.
    Used to prevent re-runs on already-approved artifacts.
    """

    approval_id: str
    manifest_sha256: str  # SHA256 of the approval manifest
    approved_by: str  # User or role ID
    approved_at: str  # ISO 8601 datetime string


class RunState(TypedDict, total=False):
    """LangGraph workflow state with lean payloads and automatic list merging.

    Fields marked as Annotated[list[...], operator.add] are automatically
    merged by LangGraph when multiple nodes write to them concurrently.
    This ensures fan-out operations (e.g., parallel thumbnail concepts)
    accumulate results correctly.

    All payload data is stored externally:
    - artifact_refs: IDs and hashes only, load via artifact repository
    - source_path: Path to source file, never embedded content
    - audit: Events and decisions, not full logs
    - provider_calls: Budget tracking, not full responses
    """

    # Identity & metadata
    run_id: str
    video_id: str
    youtube_video_id: str
    live_id: str | None  # For live streams, if applicable
    game: str | None  # Optional game label for the live recording
    spec_hash: str  # Hash of input specification for dedup

    # VOD preparation intent (local only; never grants publication).
    final_privacy: str
    optimization_level: str
    title: str | None
    from_step: str | None
    skip_vidiq: bool
    thumbnail_path: str | None
    approval_verified: bool

    # State tracking
    current_state: str  # WorkflowState enum value (e.g., 'INGESTED', 'APPROVED')
    attempt: int

    # Input source (never full content)
    source_path: str  # File path, e.g., /tmp/video.mp4
    source_sha256: str  # Content hash for cache validation

    # Execution context
    workspace: str  # Workspace directory for this run

    # Optional input paths (for feature parity with CLI)
    research_evidence_path: str | None  # Optional path to research evidence JSON
    music_licenses_path: str | None  # Optional path to music license manifest JSON

    # Set by node_detect_markers only when it actually ran detection (i.e.
    # markers.json was not already supplied manually). Used to route
    # straight to recording_brief when detection finds zero candidates,
    # since analyze() requires at least one marker.
    detected_marker_count: int | None

    # Live graph outputs: LangGraph discards undeclared channels.
    evidence_storyboard_path: str
    evidence_storyboard_sha256: str
    candidates_sha256: str
    eligible_count: int
    eligible_candidate_ids: list[str]
    automated_review_path: str
    review_decisions_sha256: str
    reviewed_candidate_ids: list[str]
    rendered_candidate_ids: list[str]
    audited_candidate_ids: list[str]
    ready_for_review_path: str
    payload_sha256: str
    recording_brief_path: str

    # Output artifacts (lean references only)
    artifact_refs: Annotated[list[ArtifactRef], operator.add]

    # Audit trail
    audit: Annotated[list[AuditEntry], operator.add]

    # Provider calls (budget and latency tracking)
    provider_calls: Annotated[list[ProviderCall], operator.add]

    # Budget tracking
    budget_spent_usd: float

    # Blockers (reasons why workflow stopped)
    blockers: Annotated[list[str], operator.add]

    # Last error if workflow failed
    last_error: str | None

    # Human approval (if workflow reached approval gate)
    approval: ApprovalRef | None


# Re-export for convenience
__all__ = [
    "RunState",
    "ArtifactRef",
    "AuditEntry",
    "ProviderCall",
    "ApprovalRef",
]
