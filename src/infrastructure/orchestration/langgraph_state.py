"""LangGraph optimization workflow state definition."""

from typing import Any, TypedDict


class OptimizationState(TypedDict, total=False):
    """State for the optimization workflow.

    All fields are optional and will be populated during execution.
    This is JSON-serializable for checkpoint persistence.
    """

    # Workflow metadata
    thread_id: str
    job_id: str

    # Source information
    internal_video_id: str
    youtube_video_id: str | None
    source_kind: str  # "local_file", "youtube_existing"
    source_path: str | None
    source_checksum: str | None

    # Request context
    requested_mode: str  # "dry_run", "max"
    current_stage: str

    # Analysis evidence
    evidence_ids: list[str]
    edit_plan_id: str | None
    seo_analysis_id: str | None

    # Assets
    thumbnail_asset_ids: list[str]
    render_version_id: str | None
    render_checksum: str | None

    # Publication
    private_upload_id: str | None
    approval_id: str | None
    approved: bool

    # Status tracking
    error_code: str | None
    error_message: str | None
    last_updated: str  # ISO 8601 timestamp
