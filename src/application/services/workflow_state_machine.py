from __future__ import annotations

from src.domain.enums.workflow_state import WorkflowState


class InvalidStateTransition(Exception):  # noqa: N818
    pass


ALLOWED_TRANSITIONS: dict[WorkflowState, set[WorkflowState]] = {
    WorkflowState.INGESTED: {WorkflowState.MEDIA_VALIDATED, WorkflowState.FAILED},
    WorkflowState.MEDIA_VALIDATED: {
        WorkflowState.VIDEO_ANALYZED,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.VIDEO_ANALYZED: {
        WorkflowState.RESEARCH_COMPLETE,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.RESEARCH_COMPLETE: {
        WorkflowState.CONTENT_STRATEGY_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.CONTENT_STRATEGY_READY: {
        WorkflowState.EDIT_PLAN_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.EDIT_PLAN_READY: {
        WorkflowState.SEO_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.SEO_READY: {
        WorkflowState.THUMBNAIL_RESEARCH_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.THUMBNAIL_RESEARCH_READY: {
        WorkflowState.THUMBNAIL_CONCEPTS_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.THUMBNAIL_CONCEPTS_READY: {
        WorkflowState.THUMBNAIL_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.THUMBNAIL_READY: {
        WorkflowState.SHORTS_READY,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.SHORTS_READY: {
        WorkflowState.QUALITY_AUDIT_PASSED,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.QUALITY_AUDIT_PASSED: {
        WorkflowState.AWAITING_HUMAN_APPROVAL,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
    },
    WorkflowState.AWAITING_HUMAN_APPROVAL: {
        WorkflowState.APPROVED,
        WorkflowState.FAILED,
        WorkflowState.CANCELLED,
        WorkflowState.RETRYING,
        WorkflowState.BLOCKED,
    },
    WorkflowState.APPROVED: {
        WorkflowState.PUBLISHED,
        WorkflowState.FAILED,
        WorkflowState.BLOCKED,
        WorkflowState.RETRYING,
    },
    WorkflowState.PUBLISHED: {
        WorkflowState.MEASURING,
        WorkflowState.FAILED,
        WorkflowState.RETRYING,
    },
    WorkflowState.MEASURING: {WorkflowState.LEARNED, WorkflowState.FAILED},
    WorkflowState.LEARNED: set(),
    WorkflowState.RETRYING: {
        WorkflowState.MEDIA_VALIDATED,
        WorkflowState.VIDEO_ANALYZED,
        WorkflowState.RESEARCH_COMPLETE,
        WorkflowState.CONTENT_STRATEGY_READY,
        WorkflowState.EDIT_PLAN_READY,
        WorkflowState.SEO_READY,
        WorkflowState.THUMBNAIL_RESEARCH_READY,
        WorkflowState.THUMBNAIL_CONCEPTS_READY,
        WorkflowState.THUMBNAIL_READY,
        WorkflowState.SHORTS_READY,
        WorkflowState.QUALITY_AUDIT_PASSED,
        WorkflowState.AWAITING_HUMAN_APPROVAL,
        WorkflowState.APPROVED,
        WorkflowState.PUBLISHED,
        WorkflowState.MEASURING,
        WorkflowState.LEARNED,
        WorkflowState.BLOCKED,
        WorkflowState.FAILED,
    },
    WorkflowState.BLOCKED: set(),
    WorkflowState.FAILED: set(),
    WorkflowState.CANCELLED: set(),
}


def validate_transition(current: WorkflowState, new_state: WorkflowState) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_state not in allowed:
        raise InvalidStateTransition(f"{current.value} -> {new_state.value} is not allowed")


def can_transition(current: WorkflowState, new_state: WorkflowState) -> bool:
    return new_state in ALLOWED_TRANSITIONS.get(current, set())


def next_state_for_completion(current: WorkflowState, completed_stage: str) -> WorkflowState:
    stage_map = {
        "media_validated": WorkflowState.MEDIA_VALIDATED,
        "video_analyzed": WorkflowState.VIDEO_ANALYZED,
        "research_complete": WorkflowState.RESEARCH_COMPLETE,
        "content_strategy_ready": WorkflowState.CONTENT_STRATEGY_READY,
        "edit_plan_ready": WorkflowState.EDIT_PLAN_READY,
        "seo_ready": WorkflowState.SEO_READY,
        "thumbnail_research_ready": WorkflowState.THUMBNAIL_RESEARCH_READY,
        "thumbnail_concepts_ready": WorkflowState.THUMBNAIL_CONCEPTS_READY,
        "thumbnail_ready": WorkflowState.THUMBNAIL_READY,
        "shorts_ready": WorkflowState.SHORTS_READY,
        "quality_audit_passed": WorkflowState.QUALITY_AUDIT_PASSED,
        "awaiting_human_approval": WorkflowState.AWAITING_HUMAN_APPROVAL,
        "approved": WorkflowState.APPROVED,
        "published": WorkflowState.PUBLISHED,
        "measuring": WorkflowState.MEASURING,
        "learned": WorkflowState.LEARNED,
    }
    return stage_map.get(completed_stage, current)


def normalize_state(value: str | WorkflowState) -> WorkflowState:
    if isinstance(value, WorkflowState):
        return value
    return WorkflowState(value)


def transition_map_snapshot() -> dict[str, list[str]]:
    return {
        state.value: [
            candidate.value for candidate in sorted(candidates, key=lambda item: item.value)
        ]
        for state, candidates in ALLOWED_TRANSITIONS.items()
    }
