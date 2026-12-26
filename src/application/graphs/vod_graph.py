"""LangGraph graph builders for VOD preparation and publishing workflows.

This module defines two graphs:
1. build_prepare_graph: Preparation pipeline (ANALYZE -> READY_FOR_REVIEW)
2. build_publish_graph: Publishing pipeline (approval verification -> remote upload)

Both graphs use the strangler fig pattern, wrapping existing pipeline_commands.py
functions in LangGraph nodes. State is kept lean (references only), and checkpoints
enable resumability.

SECURITY CONSTRAINT: prepare_graph must not import YouTubeClient or googleapiclient.
All YouTube operations are isolated in publish_graph.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.application.graphs.nodes.vod_nodes import (
    node_ingest,
    node_prepare_all,
    node_quality_gate,
    node_ready_for_review,
    node_remote,
    node_research,
    node_seo,
    node_verify_approval,
)
from src.application.graphs.state import RunState


def build_prepare_graph(
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph[RunState, None, RunState, RunState]:
    """Build the VOD preparation graph.

    Flow:
        START -> ingest -> prepare_all -> {research || seo} -> quality_gate -> ready_for_review -> END

    Notes:
    - Nodes research and seo are placeholders for future parallelization.
      For now, they're called sequentially inside prepare_all.
    - All nodes are idempotent against replay.
    - The graph terminates at ready_for_review; remote operations are in a separate graph.
    - SECURITY: This graph does NOT import YouTubeClient or googleapiclient.

    Args:
        checkpointer: LangGraph checkpoint saver (memory or postgres)

    Returns:
        Compiled StateGraph ready for ainvoke
    """
    graph: StateGraph[RunState, None, RunState, RunState] = StateGraph(RunState)

    # Add all nodes
    graph.add_node("ingest", node_ingest)
    graph.add_node("prepare_all", node_prepare_all)
    graph.add_node("research", node_research)
    graph.add_node("seo", node_seo)
    graph.add_node("quality_gate", node_quality_gate)
    graph.add_node("ready_for_review", node_ready_for_review)

    # Define edges
    graph.add_edge(START, "ingest")
    graph.add_conditional_edges(
        "ingest",
        lambda state: "blocked" if state.get("blockers") else "prepare",
        {"blocked": END, "prepare": "prepare_all"},
    )

    # Parallel edges: research and seo both follow prepare_all
    # (In this phase, they're stubs because work is done in prepare_all.
    #  Future phases will enable true parallelization.)
    graph.add_conditional_edges(
        "prepare_all",
        lambda state: ["blocked"] if state.get("blockers") else ["research", "seo"],
        {"blocked": END, "research": "research", "seo": "seo"},
    )

    # Both research and seo converge to quality_gate
    graph.add_edge("research", "quality_gate")
    graph.add_edge("seo", "quality_gate")

    graph.add_conditional_edges(
        "quality_gate",
        lambda state: "blocked" if state.get("blockers") else "ready",
        {"blocked": END, "ready": "ready_for_review"},
    )
    graph.add_edge("ready_for_review", END)

    return graph.compile(checkpointer=checkpointer)


def build_publish_graph(
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph[RunState, None, RunState, RunState]:
    """Build the VOD publishing graph.

    Flow:
        START -> verify_approval -> remote -> END

    This graph is a separate entry point, invoked only after approval.
    It performs all remote YouTube operations.

    Notes:
    - verify_approval checks authorization and manifest integrity
    - remote is the only node that imports YouTubeClient
    - The graph is compact because remote work is centralized in one node

    Args:
        checkpointer: LangGraph checkpoint saver

    Returns:
        Compiled StateGraph ready for ainvoke
    """
    graph: StateGraph[RunState, None, RunState, RunState] = StateGraph(RunState)

    # Add nodes
    graph.add_node("verify_approval", node_verify_approval)
    graph.add_node("remote", node_remote)

    # Define edges
    graph.add_edge(START, "verify_approval")
    graph.add_conditional_edges(
        "verify_approval",
        lambda state: (
            "remote"
            if state.get("approval_verified") is True and not state.get("blockers")
            else "blocked"
        ),
        {"remote": "remote", "blocked": END},
    )
    graph.add_edge("remote", END)

    return graph.compile(checkpointer=checkpointer)
