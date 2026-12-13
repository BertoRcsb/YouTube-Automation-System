"""LangGraph nodes for VOD (video-on-demand) preparation and publishing.

Nodes wrap existing functions from pipeline_commands.py using the strangler fig
pattern. Each node is idempotent against replay by checking PipelineRunStore
before re-executing work.

All nodes return partial dicts (never full state), allowing LangGraph reducers
to merge outputs from concurrent operations.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from src.application.graphs.state import RunState
from src.interfaces.cli.pipeline_commands import (
    PipelineRunStore,
    _collect_research,
    _generate_seo,
    _run_prepare,
)


async def node_ingest(state: RunState) -> dict[str, Any]:
    """Ingest phase: minimal setup, no actual work.

    In future phases, this could handle source validation, format detection, etc.
    For now, it just marks the workflow as started.
    """
    run_id = state.get("run_id", "unknown")
    store = PipelineRunStore(run_id)

    # Mark that ingestion started (idempotent)
    if not store.done("INGEST"):
        store.mark("INGEST", "DONE")

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "ingest",
                "event": "DONE",
                "detail": None,
            }
        ],
    }


async def node_prepare_all(state: RunState) -> dict[str, Any]:
    """Prepare all: thick wrapper around _run_prepare.

    Calls _run_prepare entirely, which includes:
    - ANALYZE (local content analysis)
    - RESEARCH (evidence aggregation from multiple sources)
    - EDIT_PLAN (pacing/value-signal analysis)
    - RENDER (FFmpeg-based editing)
    - SEO (title/description/tags optimization)
    - THUMBNAILS (generation and selection)
    - QUALITY_GATE (publication readiness check)
    - READY_FOR_REVIEW (release artifacts and approval preparation)

    This node is idempotent: if READY_FOR_REVIEW is already DONE,
    it returns immediately without re-executing work.
    """
    run_id = state.get("run_id", "unknown")
    store = PipelineRunStore(run_id)

    # Idempotency check: if prepare is already done, skip
    if store.done("READY_FOR_REVIEW"):
        return {
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "prepare_all",
                    "event": "SKIPPED_ALREADY_DONE",
                    "detail": None,
                }
            ],
        }

    # Extract parameters from state (these were set by CLI before graph invocation)
    video_file = state.get("source_path", "")
    final_privacy = state.state.get("final_privacy", "public") if hasattr(state, "state") else "public"
    optimization_level = state.state.get("optimization_level", "MAX") if hasattr(state, "state") else "MAX"
    game = state.state.get("game", "") if hasattr(state, "state") else ""
    title = None  # Already in run_id-based store if provided
    from_step = None

    # Call the full prepare pipeline
    result_store = await _run_prepare(
        video_file=video_file,
        final_privacy=final_privacy,
        optimization_level=optimization_level,
        game=game,
        title=title,
        run_id=run_id,
        from_step=from_step,
        skip_vidiq=False,
    )

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "prepare_all",
                "event": "DONE",
                "detail": None,
            }
        ],
    }


async def node_research(state: RunState) -> dict[str, Any]:
    """Research phase: thin wrapper around _collect_research.

    This node is separate (even though research is called inside _run_prepare)
    to enable parallelization in future phases. For now, it's a stub that
    returns immediately since _run_prepare already handles it.

    In future phases, _run_prepare will be refactored to skip research,
    and this node will do the actual work in parallel with node_seo.
    """
    run_id = state.get("run_id", "unknown")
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
    run_id = state.get("run_id", "unknown")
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
    """Quality gate phase: already run inside prepare_all, just verify.

    This node checks that QUALITY_GATE is DONE, signaling that the
    video has passed publication readiness checks.
    """
    run_id = state.get("run_id", "unknown")
    store = PipelineRunStore(run_id)

    if not store.done("QUALITY_GATE"):
        return {
            "blockers": ["QUALITY_GATE not completed in prepare_all"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "quality_gate",
                    "event": "BLOCKED",
                    "detail": "QUALITY_GATE step not marked DONE",
                }
            ],
        }

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "quality_gate",
                "event": "DONE",
                "detail": None,
            }
        ],
    }


async def node_ready_for_review(state: RunState) -> dict[str, Any]:
    """Ready for review phase: generate final artifacts for human review.

    This node verifies that READY_FOR_REVIEW step is DONE and returns
    the state for approval.
    """
    run_id = state.get("run_id", "unknown")
    store = PipelineRunStore(run_id)

    if not store.done("READY_FOR_REVIEW"):
        return {
            "blockers": ["READY_FOR_REVIEW not completed in prepare_all"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "ready_for_review",
                    "event": "BLOCKED",
                    "detail": "READY_FOR_REVIEW step not marked DONE",
                }
            ],
        }

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "ready_for_review",
                "event": "DONE",
                "detail": None,
            }
        ],
    }


async def node_verify_approval(state: RunState) -> dict[str, Any]:
    """Verify approval before remote publishing.

    This node checks that the workflow has been approved and that the
    manifest_sha256 matches, ensuring the approved artifacts haven't changed.
    """
    from src.interfaces.cli.pipeline_commands import (
        _manifest_sha256,
        _publication_manifest,
        _verify_release,
    )

    run_id = state.get("run_id", "unknown")
    store = PipelineRunStore(run_id)

    # Check approval state
    approval = store.state.get("approval", {})
    if not approval.get("approved"):
        return {
            "blockers": ["Run not approved. Execute: make approve-run RUN_ID={run_id}"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "verify_approval",
                    "event": "BLOCKED",
                    "detail": "Run not approved",
                }
            ],
        }

    # Verify release integrity
    try:
        _verify_release(store)
    except Exception as exc:
        return {
            "blockers": [f"Release verification failed: {str(exc)[:200]}"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "verify_approval",
                    "event": "BLOCKED",
                    "detail": str(exc)[:200],
                }
            ],
        }

    # Verify manifest hasn't changed since approval
    current_manifest = _publication_manifest(store)
    current_hash = _manifest_sha256(current_manifest)
    approved_hash = approval.get("manifest_sha256")

    if not approved_hash or approved_hash != current_hash:
        return {
            "blockers": [
                "Approved publication manifest changed; create and approve a new READY_FOR_REVIEW run"
            ],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "verify_approval",
                    "event": "BLOCKED",
                    "detail": "manifest_sha256 mismatch",
                }
            ],
        }

    # Verify release_id matches
    if approval.get("release_id") != store.get("release_id"):
        return {
            "blockers": ["Approved release_id does not match the immutable release"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "verify_approval",
                    "event": "BLOCKED",
                    "detail": "release_id mismatch",
                }
            ],
        }

    return {
        "audit": [
            {
                "at": datetime.now(UTC).isoformat(),
                "node": "verify_approval",
                "event": "DONE",
                "detail": None,
            }
        ],
    }


async def node_remote(state: RunState) -> dict[str, Any]:
    """Remote publishing phase: upload to YouTube and apply metadata.

    This node wraps _run_remote, which performs all remote operations:
    upload, metadata application, thumbnail setting, privacy changes, etc.

    This is the ONLY node that imports YouTubeClient/googleapiclient.
    All other nodes (ingest, prepare_all, research, seo, quality_gate,
    ready_for_review, verify_approval) are forbidden from importing YouTube.
    """
    from src.interfaces.cli.pipeline_commands import _run_remote

    run_id = state.get("run_id", "unknown")

    try:
        result_store = await _run_remote(run_id)
        return {
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "remote",
                    "event": "DONE",
                    "detail": None,
                }
            ],
        }
    except Exception as exc:
        return {
            "blockers": [f"Remote publishing failed: {str(exc)[:200]}"],
            "audit": [
                {
                    "at": datetime.now(UTC).isoformat(),
                    "node": "remote",
                    "event": "FAILED",
                    "detail": str(exc)[:200],
                }
            ],
        }
