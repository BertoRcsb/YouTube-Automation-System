"""LangGraph nodes for VOD (video-on-demand) preparation and publishing.

Nodes wrap existing functions from pipeline_commands.py using the strangler fig
pattern. Each node is idempotent against replay by checking PipelineRunStore
before re-executing work.

All nodes return partial dicts (never full state), allowing LangGraph reducers
to merge outputs from concurrent operations.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import click

from src.application.graphs.state import RunState
from src.application.graphs.vod_contract import PrepareOptions, validate_run_id
from src.interfaces.cli.pipeline_commands import (
    PREPARE_STEPS,
    PipelineRunStore,
    _assert_ready_release,
    _manifest_sha256,
    _publication_manifest,
    _run_prepare,
)


def _audit(node: str, event: str, detail: str | None = None) -> dict[str, Any]:
    return {
        "audit": [
            {"at": datetime.now(UTC).isoformat(), "node": node, "event": event, "detail": detail}
        ]
    }


def _blocked(node: str, detail: str) -> dict[str, Any]:
    return {**_audit(node, "BLOCKED", detail), "blockers": [detail]}


async def node_ingest(state: RunState) -> dict[str, Any]:
    """Validate graph inputs before any run directory or expensive preparation."""
    try:
        options = PrepareOptions.from_state(state)
        if options.from_step is not None and options.from_step not in PREPARE_STEPS:
            raise ValueError("Only local preparation steps can be reopened")
        store = PipelineRunStore(options.run_id)
        # A reviewed/approved run replay is read-only, even for checkpoints
        # created before the graph introduced an INGEST step.
        if not store.path.exists():
            store.mark("INGEST", "DONE")
    except (ValueError, click.ClickException) as exc:
        return _blocked("ingest", str(exc))
    return _audit("ingest", "DONE")


async def node_prepare_all(state: RunState) -> dict[str, Any]:
    """Use exactly the owner options from the graph checkpoint.

    The linear preparation service owns replay, source identity, re-opening,
    quality and immutable release checks. Never skip it based on status alone.
    """
    try:
        options = PrepareOptions.from_state(state)
        await _run_prepare(
            video_file=options.source_path,
            final_privacy=options.final_privacy,
            optimization_level=options.optimization_level,
            game=options.game,
            title=options.title,
            run_id=options.run_id,
            from_step=options.from_step,
            skip_vidiq=options.skip_vidiq,
            thumbnail_path=options.thumbnail_path,
            expected_source_sha256=state.get("source_sha256") or None,
        )
    except (ValueError, click.ClickException) as exc:
        return _blocked("prepare_all", str(exc))
    return _audit("prepare_all", "DONE")


async def node_research(state: RunState) -> dict[str, Any]:
    """Research phase: thin wrapper around _collect_research.

    This node is separate (even though research is called inside _run_prepare)
    to enable parallelization in future phases. For now, it's a stub that
    returns immediately since _run_prepare already handles it.

    In future phases, _run_prepare will be refactored to skip research,
    and this node will do the actual work in parallel with node_seo.
    """
    run_id = validate_run_id(state.get("run_id"))
    store = PipelineRunStore(run_id)

    # For now, research is already done inside node_prepare_all
    # This node is a placeholder for future parallelization
    if store.done("RESEARCH"):
        return {
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "research",
                    "event": "SKIPPED_ALREADY_DONE",
                    "detail": None,
                }
            ],
        }

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "research",
                "event": "SKIPPED",
                "detail": "research already completed in prepare_all",
            }
        ],
    }


async def node_seo(state: RunState) -> dict[str, Any]:
    """SEO phase: thin wrapper around _generate_seo.

    This node is separate (even though SEO is called inside _run_prepare)
    to enable parallelization in future phases. For now, it's a stub that
    returns immediately since _run_prepare already handles it.

    In future phases, _run_prepare will be refactored to skip SEO,
    and this node will do the actual work in parallel with node_research.
    """
    run_id = validate_run_id(state.get("run_id"))
    store = PipelineRunStore(run_id)

    # For now, SEO is already done inside node_prepare_all
    # This node is a placeholder for future parallelization
    if store.done("SEO"):
        return {
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "seo",
                    "event": "SKIPPED_ALREADY_DONE",
                    "detail": None,
                }
            ],
        }

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "seo",
                "event": "SKIPPED",
                "detail": "seo already completed in prepare_all",
            }
        ],
    }


async def node_quality_gate(state: RunState) -> dict[str, Any]:
    """Required quality is not fulfilled by an optional SKIPPED state."""
    store = PipelineRunStore(validate_run_id(state.get("run_id")))
    quality = store.get("quality_gate") or {}
    if (
        store.step_status("QUALITY_GATE") != "DONE"
        or not isinstance(quality, dict)
        or quality.get("status") != "PASS"
    ):
        return _blocked("quality_gate", "QUALITY_GATE has no passing evidence")
    return _audit("quality_gate", "DONE")


async def node_ready_for_review(state: RunState) -> dict[str, Any]:
    """Verify the durable local review report and immutable release."""
    try:
        store = PipelineRunStore(validate_run_id(state.get("run_id")))
        _assert_ready_release(store)
    except (ValueError, click.ClickException) as exc:
        return _blocked("ready_for_review", str(exc))
    return _audit("ready_for_review", "DONE")


async def node_verify_approval(state: RunState) -> dict[str, Any]:
    """Check local approval without granting any remote-write authority."""
    try:
        store = PipelineRunStore(validate_run_id(state.get("run_id")))
        approval = store.state.get("approval")
        if not isinstance(approval, dict) or approval.get("approved") is not True:
            raise click.ClickException(
                f"Run not approved. Execute: make approve-run RUN_ID={store.run_id}"
            )
        _assert_ready_release(store)
        current_hash = _manifest_sha256(_publication_manifest(store))
        if approval.get("manifest_sha256") != current_hash:
            raise click.ClickException(
                "Approved publication manifest changed; create and approve a new READY_FOR_REVIEW run"
            )
        if not store.get("release_id") or approval.get("release_id") != store.get("release_id"):
            raise click.ClickException("Approved release_id does not match the immutable release")
    except (ValueError, click.ClickException) as exc:
        return {**_blocked("verify_approval", str(exc)), "approval_verified": False}
    return {**_audit("verify_approval", "DONE"), "approval_verified": True}


async def node_remote(state: RunState) -> dict[str, Any]:
    """Legacy graph remains blocked by the remote write guard.

    A graph approval flag alone can never authorize publication. Direct
    invocation and failed verification both stop before the legacy service.
    """
    from src.interfaces.cli.pipeline_commands import _run_remote

    if state.get("approval_verified") is not True or state.get("blockers"):
        return _blocked("remote", "Local approval has not passed verification")
    try:
        run_id = validate_run_id(state.get("run_id"))
        # The service itself calls reject_legacy_remote_write before any API.
        await _run_remote(run_id)
    except Exception as exc:
        return {
            **_audit("remote", "FAILED", str(exc)[:200]),
            "blockers": [f"Remote publishing failed: {str(exc)[:200]}"],
        }
    # Even a local return cannot establish an OwnerOrder/readback contract.
    return _blocked("remote", "Legacy graph does not authorize remote publication")
