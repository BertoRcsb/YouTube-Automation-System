from __future__ import annotations

from dataclasses import dataclass

from src.domain.enums.workflow_state import WorkflowState


@dataclass(frozen=True, slots=True)
class WorkflowTaskSpec:
    task_type: str
    agent_name: str
    output_artifact_type: str | None
    next_state: WorkflowState


TASK_REGISTRY: dict[WorkflowState, WorkflowTaskSpec] = {
    WorkflowState.MEDIA_VALIDATED: WorkflowTaskSpec(
        "video_forensics", "video_forensics", "VIDEO_MAP", WorkflowState.VIDEO_ANALYZED
    ),
    WorkflowState.RESEARCH_COMPLETE: WorkflowTaskSpec(
        "content_strategy",
        "content_strategy",
        "CONTENT_STRATEGY",
        WorkflowState.CONTENT_STRATEGY_READY,
    ),
    WorkflowState.CONTENT_STRATEGY_READY: WorkflowTaskSpec(
        "story_edit", "story_edit", "EDIT_PLAN", WorkflowState.EDIT_PLAN_READY
    ),
    WorkflowState.EDIT_PLAN_READY: WorkflowTaskSpec(
        "seo_architecture", "seo_architect", "SEO_PLAN", WorkflowState.SEO_READY
    ),
    WorkflowState.SEO_READY: WorkflowTaskSpec(
        "thumbnail_research",
        "thumbnail_research",
        "THUMBNAIL_RESEARCH",
        WorkflowState.THUMBNAIL_RESEARCH_READY,
    ),
    WorkflowState.THUMBNAIL_RESEARCH_READY: WorkflowTaskSpec(
        "thumbnail_concepts",
        "thumbnail_concepts",
        "THUMBNAIL_CONCEPTS",
        WorkflowState.THUMBNAIL_CONCEPTS_READY,
    ),
    WorkflowState.THUMBNAIL_CONCEPTS_READY: WorkflowTaskSpec(
        "thumbnail_candidates",
        "thumbnail_candidates",
        "THUMBNAIL_CANDIDATES",
        WorkflowState.THUMBNAIL_READY,
    ),
    WorkflowState.THUMBNAIL_READY: WorkflowTaskSpec(
        "thumbnail_evaluation",
        "thumbnail_evaluation",
        "THUMBNAIL_EVALUATION",
        WorkflowState.SHORTS_READY,
    ),
    WorkflowState.SHORTS_READY: WorkflowTaskSpec(
        "shorts_plan", "shorts_agent", "SHORTS_PLAN", WorkflowState.QUALITY_AUDIT_PASSED
    ),
    WorkflowState.QUALITY_AUDIT_PASSED: WorkflowTaskSpec(
        "quality_audit", "quality_auditor", "QUALITY_AUDIT", WorkflowState.AWAITING_HUMAN_APPROVAL
    ),
}


def task_spec_for(state: WorkflowState) -> WorkflowTaskSpec:
    try:
        return TASK_REGISTRY[state]
    except KeyError as exc:
        raise ValueError(f"No task contract registered for {state.value}") from exc
