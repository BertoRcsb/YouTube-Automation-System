"""LangGraph workflow for live→shorts automation.

Graph flow:
START → capture → detect_markers → [branch] → evidence → analyze → [branch] → review → render → audit_render → finalize → END
                                  │                                │
                                  └─ (0 detected) → recording_brief ┴─ (if eligible_count == 0) → recording_brief → END

detect_markers auto-detects candidate markers from real frames/audio/
transcript (src.application.services.live_moment_detection) ONLY when
markers.json hasn't already been supplied manually; manual markers always
win and skip detection entirely.

The graph is idempotent: it can be resumed from any checkpoint, and re-executed
nodes will skip their work if output artifacts already exist with correct hashes.

RESTRICTION: This graph contains NO imports of YouTubeClient or googleapiclient.
Upload and publication are external, behind human approval.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.application.graphs.nodes.live_nodes import (
    node_analyze,
    node_audit_render,
    node_capture,
    node_detect_markers,
    node_evidence_markers,
    node_finalize,
    node_recording_brief,
    node_render,
    node_review,
)
from src.application.graphs.state import RunState


def _should_skip_after_detection(state: RunState) -> str:
    """Route to recording_brief if auto-detection ran and found zero
    candidates (manually-supplied markers.json never sets this field, so
    the default is to continue to evidence as before).
    """
    detected_count = state.get("detected_marker_count")
    if detected_count is not None and detected_count == 0:
        return "recording_brief"
    return "evidence"


def _should_skip_to_brief(state: RunState) -> str:
    """Route to recording_brief if no eligible candidates, else continue to review."""
    eligible_count = state.get("eligible_count", 0)
    if eligible_count == 0:
        return "recording_brief"
    return "review"


def _route_after_review(state: RunState) -> str:
    """Stop the graph when audiovisual evidence or human review is blocked."""
    return "blocked" if state.get("blockers") else "render"


def build_live_graph(
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph[RunState, None, RunState, RunState]:
    """Build the live→shorts LangGraph workflow.

    Args:
        checkpointer: Optional LangGraph checkpoint saver for resumability.
                      If None, uses in-memory storage.

    Returns:
        Compiled StateGraph ready for invocation.
    """
    builder: StateGraph[RunState, None, RunState, RunState] = StateGraph(RunState)

    # Add nodes
    builder.add_node("capture", node_capture)
    builder.add_node("detect_markers", node_detect_markers)
    builder.add_node("evidence", node_evidence_markers)
    builder.add_node("analyze", node_analyze)
    builder.add_node("review", node_review)
    builder.add_node("render", node_render)
    builder.add_node("audit_render", node_audit_render)
    builder.add_node("finalize", node_finalize)
    builder.add_node("recording_brief", node_recording_brief)

    # Add edges
    builder.add_edge(START, "capture")
    builder.add_edge("capture", "detect_markers")
    builder.add_conditional_edges(
        "detect_markers",
        _should_skip_after_detection,
        {
            "evidence": "evidence",
            "recording_brief": "recording_brief",
        },
    )
    builder.add_edge("evidence", "analyze")

    # Conditional branch: if eligible_count == 0, go to recording_brief; else review
    builder.add_conditional_edges(
        "analyze",
        _should_skip_to_brief,
        {
            "review": "review",
            "recording_brief": "recording_brief",
        },
    )

    # Main flow (if eligible candidates exist)
    builder.add_conditional_edges(
        "review",
        _route_after_review,
        {"render": "render", "blocked": END},
    )
    builder.add_edge("render", "audit_render")
    builder.add_edge("audit_render", "finalize")
    builder.add_edge("finalize", END)

    # Alternative flow (no eligible candidates)
    builder.add_edge("recording_brief", END)

    # Compile with optional checkpointer
    return builder.compile(checkpointer=checkpointer)


__all__ = ["build_live_graph"]
