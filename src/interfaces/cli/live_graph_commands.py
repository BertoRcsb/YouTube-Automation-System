"""CLI commands for the live→shorts LangGraph workflow.

Commands:
- live-graph run <live_id> <source>: Start/resume a workflow run
- live-graph status <live_id>: Check workflow status
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import click

from src.application.graphs.live_graph import build_live_graph
from src.infrastructure.persistence.langgraph_checkpointer import build_checkpointer
from src.application.graphs.state import RunState


@click.group(name="live-graph")
def live_graph_group():
    """Live-to-Shorts LangGraph workflow commands."""
    pass


@live_graph_group.command(name="run")
@click.argument("live_id")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--research",
    "research_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Optional research evidence JSON file",
)
@click.option(
    "--music-licenses",
    "music_licenses_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Optional music license manifest JSON file",
)
def run_command(
    live_id: str,
    source: Path,
    research_path: Path | None,
    music_licenses_path: Path | None,
) -> None:
    """Start or resume a live→shorts workflow.

    LIVE_ID: Unique identifier for this live stream (alphanumeric + . - _)
    SOURCE: Path to captured video file (must exist)

    This command runs the workflow locally and stops at READY_FOR_REVIEW,
    awaiting human approval before any remote write.
    """
    try:
        result = asyncio.run(
            _run_workflow(
                live_id=live_id,
                source=source,
                research_path=research_path,
                music_licenses_path=music_licenses_path,
            )
        )
        _echo_json(result)
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_graph_group.command(name="status")
@click.argument("live_id")
def status_command(live_id: str) -> None:
    """Check the workflow status for a live_id.

    Returns the current state and any blocking issues.
    """
    try:
        result = asyncio.run(_check_status(live_id))
        _echo_json(result)
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


async def _run_workflow(
    live_id: str,
    source: Path,
    research_path: Path | None = None,
    music_licenses_path: Path | None = None,
) -> dict[str, Any]:
    """Execute the workflow and return the result.

    Args:
        live_id: Unique identifier for the live stream
        source: Path to the source video file
        research_path: Optional path to research evidence JSON
        music_licenses_path: Optional path to music license manifest JSON

    Returns:
        Result dict with status, run_id, state, and artifact paths
    """
    # Initialize state
    initial_state: RunState = {
        "run_id": f"live-{live_id}",
        "live_id": live_id,
        "video_id": "",
        "youtube_video_id": "",
        "source_path": str(source.resolve()),
        "source_sha256": "",
        "workspace": str(Path(f"storage/live_capture/{live_id}/shorts_pipeline").resolve()),
        "spec_hash": "",
        "current_state": "INGESTED",
        "attempt": 0,
        "research_evidence_path": str(research_path.resolve()) if research_path else None,
        "music_licenses_path": str(music_licenses_path.resolve()) if music_licenses_path else None,
        "artifact_refs": [],
        "audit": [],
        "provider_calls": [],
        "budget_spent_usd": 0.0,
        "blockers": [],
        "last_error": None,
        "approval": None,
    }

    # Build and run graph
    async with build_checkpointer(checkpointer_type="memory") as checkpointer:
        graph = build_live_graph(checkpointer=checkpointer)
        config = {"configurable": {"thread_id": initial_state["run_id"]}}
        result = await graph.ainvoke(initial_state, config=config)

    # Extract key outputs
    status = "READY_FOR_REVIEW" if Path(result.get("ready_for_review_path", "")).exists() else "BLOCKED"
    if result.get("recording_brief_path") and Path(result["recording_brief_path"]).exists():
        status = "RECORDING_BRIEF"

    return {
        "run_id": result.get("run_id"),
        "live_id": live_id,
        "status": status,
        "eligible_count": result.get("eligible_count", 0),
        "rendered_count": len(result.get("rendered_candidate_ids", [])),
        "ready_for_review_path": result.get("ready_for_review_path"),
        "recording_brief_path": result.get("recording_brief_path"),
        "remote_writes": 0,
    }


async def _check_status(live_id: str) -> dict[str, Any]:
    """Check the current status of a workflow.

    Args:
        live_id: Unique identifier for the live stream

    Returns:
        Status dict with current state and artifact paths
    """
    workspace = Path(f"storage/live_capture/{live_id}/shorts_pipeline")

    status_files = {
        "source": workspace / "source.json",
        "candidates": workspace / "candidates.json",
        "ready_for_review": workspace / "ready_for_review.json",
        "recording_brief": workspace / "recording_brief.json",
    }

    current_state = "UNKNOWN"
    if status_files["ready_for_review"].exists():
        current_state = "READY_FOR_REVIEW"
    elif status_files["recording_brief"].exists():
        current_state = "RECORDING_BRIEF"
    elif status_files["candidates"].exists():
        current_state = "ANALYZED"
    elif status_files["source"].exists():
        current_state = "CAPTURED"

    available_paths = {}
    for name, path in status_files.items():
        if path.exists():
            available_paths[name] = str(path)

    return {
        "live_id": live_id,
        "status": current_state,
        "workspace": str(workspace),
        "available_artifacts": available_paths,
        "remote_writes": 0,
    }


def _echo_json(obj: Any) -> None:
    """Output a JSON object to stdout."""
    click.echo(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def register(cli: click.Group) -> None:
    """Register the live-graph command group with the main CLI."""
    cli.add_command(live_graph_group)


__all__ = ["live_graph_group", "register"]
