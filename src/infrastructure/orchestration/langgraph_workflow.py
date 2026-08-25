"""LangGraph optimization workflow builder."""

from datetime import UTC, datetime

import structlog
from langgraph.graph import StateGraph

from src.infrastructure.orchestration.langgraph_state import OptimizationState

logger = structlog.get_logger(__name__)


def build_optimization_workflow() -> StateGraph:
    """Build the optimization workflow graph.

    The workflow orchestrates video analysis, optimization, and publication
    with human-in-the-loop approval.

    Nodes:
    1. validate_request - Validate input parameters
    2. resolve_source - Resolve video source (local or YouTube)
    3. analyze_content - Analyze video content
    4. collect_vidiq_evidence - Collect vidIQ research and validation
    5. build_optimization - Build optimization plan (SEO, thumbnails, edits)
    6. validate_quality - Validate output quality
    7. render_assets - Render video, thumbnails, metadata
    8. prepare_private_upload - Prepare for private YouTube upload
    9. await_human_approval - Human approval point
    10. publish_approved - Publish after approval
    11. confirm_remote_state - Confirm publication on YouTube
    12. finish - Complete workflow

    Returns:
        StateGraph: The configured workflow graph
    """
    workflow = StateGraph(OptimizationState)

    # Define nodes
    workflow.add_node("validate_request", _validate_request)
    workflow.add_node("resolve_source", _resolve_source)
    workflow.add_node("analyze_content", _analyze_content)
    workflow.add_node("collect_vidiq_evidence", _collect_vidiq_evidence)
    workflow.add_node("build_optimization", _build_optimization)
    workflow.add_node("validate_quality", _validate_quality)
    workflow.add_node("render_assets", _render_assets)
    workflow.add_node("prepare_private_upload", _prepare_private_upload)
    workflow.add_node("await_human_approval", _await_human_approval)
    workflow.add_node("publish_approved", _publish_approved)
    workflow.add_node("confirm_remote_state", _confirm_remote_state)
    workflow.add_node("finish", _finish)

    # Define edges
    workflow.add_edge("validate_request", "resolve_source")
    workflow.add_edge("resolve_source", "analyze_content")
    workflow.add_edge("analyze_content", "collect_vidiq_evidence")
    workflow.add_edge("collect_vidiq_evidence", "build_optimization")
    workflow.add_edge("build_optimization", "validate_quality")
    workflow.add_edge("validate_quality", "render_assets")
    workflow.add_edge("render_assets", "prepare_private_upload")
    workflow.add_edge("prepare_private_upload", "await_human_approval")
    workflow.add_conditional_edges(
        "await_human_approval",
        _route_after_approval,
        {
            "publish_approved": "publish_approved",
            "finish": "finish",
        },
    )
    workflow.add_edge("publish_approved", "confirm_remote_state")
    workflow.add_edge("confirm_remote_state", "finish")

    # Set entry point
    workflow.set_entry_point("validate_request")

    return workflow


async def _validate_request(state: OptimizationState) -> OptimizationState:
    """Validate request parameters."""
    logger.info("validate_request", job_id=state.get("job_id"))
    state["current_stage"] = "validating"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _resolve_source(state: OptimizationState) -> OptimizationState:
    """Resolve video source."""
    logger.info("resolve_source", job_id=state.get("job_id"))
    state["current_stage"] = "resolving_source"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _analyze_content(state: OptimizationState) -> OptimizationState:
    """Analyze video content."""
    logger.info("analyze_content", job_id=state.get("job_id"))
    state["current_stage"] = "analyzing"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _collect_vidiq_evidence(state: OptimizationState) -> OptimizationState:
    """Collect vidIQ evidence."""
    logger.info("collect_vidiq_evidence", job_id=state.get("job_id"))
    state["current_stage"] = "collecting_evidence"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _build_optimization(state: OptimizationState) -> OptimizationState:
    """Build optimization plan."""
    logger.info("build_optimization", job_id=state.get("job_id"))
    state["current_stage"] = "building_optimization"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _validate_quality(state: OptimizationState) -> OptimizationState:
    """Validate output quality."""
    logger.info("validate_quality", job_id=state.get("job_id"))
    state["current_stage"] = "validating_quality"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _render_assets(state: OptimizationState) -> OptimizationState:
    """Render video, thumbnails, metadata."""
    logger.info("render_assets", job_id=state.get("job_id"))
    state["current_stage"] = "rendering"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _prepare_private_upload(state: OptimizationState) -> OptimizationState:
    """Prepare for private upload."""
    logger.info("prepare_private_upload", job_id=state.get("job_id"))
    state["current_stage"] = "preparing_upload"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _await_human_approval(state: OptimizationState) -> OptimizationState:
    """Await human approval (interrupt point)."""
    logger.info("await_human_approval", job_id=state.get("job_id"))
    state["current_stage"] = "awaiting_approval"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


def _route_after_approval(state: OptimizationState) -> str:
    return "publish_approved" if state.get("approved") else "finish"


async def _publish_approved(state: OptimizationState) -> OptimizationState:
    """Publish after approval."""
    logger.info("publish_approved", job_id=state.get("job_id"))
    if not state.get("approved"):
        raise ValueError("Publication requires explicit approval")
    state["current_stage"] = "publishing"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _confirm_remote_state(state: OptimizationState) -> OptimizationState:
    """Confirm publication state on YouTube."""
    logger.info("confirm_remote_state", job_id=state.get("job_id"))
    state["current_stage"] = "confirming"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state


async def _finish(state: OptimizationState) -> OptimizationState:
    """Finish workflow."""
    logger.info("finish", job_id=state.get("job_id"))
    state["current_stage"] = "finished"
    state["last_updated"] = datetime.now(UTC).isoformat()
    return state
