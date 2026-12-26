"""CLI commands for the live→shorts LangGraph workflow.

Commands:
- live-graph run <live_id> <source>: Start/resume a workflow run
- live-graph status <live_id>: Check workflow status
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import click
from langchain_core.runnables import RunnableConfig

from src.application.graphs.live_graph import build_live_graph
from src.application.graphs.state import RunState
from src.application.graphs.vod_contract import validate_run_id
from src.application.services.live_shorts_pipeline import _canonical_hash
from src.infrastructure.persistence.langgraph_checkpointer import build_checkpointer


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


def _live_document(
    workspace: Path, raw_path: str | None, filename: str, live_id: str
) -> dict[str, object] | None:
    """Read only canonical non-symlink artifact files of this live workspace."""
    if not raw_path:
        return None
    path = Path(raw_path)
    try:
        resolved = path.resolve()
        expected = workspace.resolve() / filename
        if path.is_symlink() or resolved != expected or not resolved.is_file():
            return None
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get("live_id") != live_id:
        return None
    return dict(value)


def _ready_payload_matches(
    workspace: Path, live_id: str, report: dict[str, object], source_sha256: str
) -> bool:
    """Check local artifact integrity, not authority to publish."""
    manifest = _live_document(
        workspace, str(workspace / "evidence_manifest.json"), "evidence_manifest.json", live_id
    )
    if (
        manifest is None
        or manifest.get("state") != "READY_FOR_REVIEW"
        or manifest.get("source_qc_passed") is not True
        or manifest.get("remote_writes_performed") is not False
        or manifest.get("publish_capability_present") is not False
    ):
        return False
    files = manifest.get("files")
    if not isinstance(files, list):
        return False
    required = {
        "source.json",
        "pipeline_state.json",
        "ready_for_review.json",
        "research_evidence.json",
        "review_decisions.json",
        "approved_metadata.json",
        "render_qc.json",
        "candidates.json",
    }
    license_name = "music_license_manifest.json"
    license_path = workspace / license_name
    if license_path.exists() or license_path.is_symlink():
        required.add(license_name)
    try:
        documents: dict[str, object] = {}
        for name in required:
            matches = [
                entry for entry in files if isinstance(entry, dict) and entry.get("path") == name
            ]
            path = workspace / name
            if len(matches) != 1 or path.is_symlink() or not path.is_file():
                return False
            raw = path.read_bytes()
            if matches[0].get("sha256") != hashlib.sha256(raw).hexdigest():
                return False
            document = json.loads(raw)
            if not isinstance(document, dict):
                return False
            documents[name] = document
    except (OSError, ValueError):
        return False

    if documents["ready_for_review.json"] != report:
        return False
    source = documents["source.json"]
    if not isinstance(source, dict) or source.get("sha256") != source_sha256:
        return False
    approved = report.get("approved_candidates")
    if not isinstance(approved, list) or len(approved) != report.get("approved_count"):
        return False
    return report.get("payload_sha256") == _canonical_hash(
        {
            "source_sha256": source_sha256,
            "research": documents["research_evidence.json"],
            "approved": approved,
            "music_license_manifest": documents.get(license_name, {}),
        }
    )


def _verified_ready_document(
    workspace: Path,
    path: str | None,
    live_id: str,
    source_sha256: str | None,
    payload_sha256: str | None = None,
) -> bool:
    report = _live_document(workspace, path, "ready_for_review.json", live_id)
    persisted = _live_document(
        workspace, str(workspace / "pipeline_state.json"), "pipeline_state.json", live_id
    )
    if report is None or persisted is None or not source_sha256:
        return False
    gates = report.get("gates")
    count = report.get("approved_count")
    report_hash = report.get("payload_sha256")
    return (
        persisted.get("current_state") == "READY_FOR_REVIEW"
        and report.get("status") == "READY_FOR_REVIEW"
        and isinstance(count, int)
        and count > 0
        and isinstance(gates, dict)
        and bool(gates)
        and all(value is True for value in gates.values())
        and report.get("source_sha256") == source_sha256
        and isinstance(report_hash, str)
        and bool(report_hash)
        and (payload_sha256 is None or payload_sha256 == report_hash)
        and _ready_payload_matches(workspace, live_id, report, source_sha256)
        and report.get("remote_writes_performed") is False
        and report.get("publication_authorized") is False
    )


def _graph_live_status(result: RunState, workspace: Path, live_id: str) -> str:
    if result.get("blockers"):
        return "BLOCKED"
    if result.get("payload_sha256") and _verified_ready_document(
        workspace,
        result.get("ready_for_review_path"),
        live_id,
        result.get("source_sha256"),
        result.get("payload_sha256"),
    ):
        return "READY_FOR_REVIEW"
    brief = _live_document(
        workspace, result.get("recording_brief_path"), "recording_brief.json", live_id
    )
    if brief is not None and brief.get("remote_writes_performed") is False:
        return "RECORDING_BRIEF"
    return "BLOCKED"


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
    validate_run_id(live_id)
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
        config: RunnableConfig = {"configurable": {"thread_id": initial_state["run_id"]}}
        graph_output = await graph.ainvoke(initial_state, config=config, version="v2")

    result = graph_output.value
    if graph_output.interrupts:
        return {
            "run_id": initial_state["run_id"],
            "live_id": live_id,
            "status": "BLOCKED",
            "blockers": ["Graph execution interrupted"],
            "remote_writes": 0,
        }

    # Never infer READY from an absent path (Path("") resolves to cwd).
    status = _graph_live_status(result, Path(initial_state["workspace"]), live_id)

    return {
        "run_id": result.get("run_id"),
        "live_id": live_id,
        "status": status,
        "eligible_count": result.get("eligible_count", 0),
        "rendered_count": len(result.get("rendered_candidate_ids", [])),
        "ready_for_review_path": result.get("ready_for_review_path"),
        "recording_brief_path": result.get("recording_brief_path"),
        "blockers": result.get("blockers", []),
        "remote_writes": 0,
    }


async def _check_status(live_id: str) -> dict[str, Any]:
    """Check the current status of a workflow.

    Args:
        live_id: Unique identifier for the live stream

    Returns:
        Status dict with current state and artifact paths
    """
    validate_run_id(live_id)
    workspace = Path(f"storage/live_capture/{live_id}/shorts_pipeline")

    status_files = {
        "source": workspace / "source.json",
        "candidates": workspace / "candidates.json",
        "ready_for_review": workspace / "ready_for_review.json",
        "recording_brief": workspace / "recording_brief.json",
    }

    current_state = "UNKNOWN"
    source_doc = _live_document(workspace, str(status_files["source"]), "source.json", live_id)
    source_hash = source_doc.get("sha256") if source_doc else None
    if status_files["ready_for_review"].exists():
        current_state = (
            "READY_FOR_REVIEW"
            if _verified_ready_document(
                workspace,
                str(status_files["ready_for_review"]),
                live_id,
                source_hash if isinstance(source_hash, str) else None,
            )
            else "BLOCKED"
        )
    elif status_files["recording_brief"].exists():
        brief = _live_document(
            workspace, str(status_files["recording_brief"]), "recording_brief.json", live_id
        )
        current_state = (
            "RECORDING_BRIEF"
            if brief and brief.get("remote_writes_performed") is False
            else "BLOCKED"
        )
    elif status_files["candidates"].is_file():
        current_state = "ANALYZED"
    elif source_doc is not None:
        current_state = "CAPTURED"

    available_paths = {}
    for name, path in status_files.items():
        if path.is_file() and not path.is_symlink():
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
