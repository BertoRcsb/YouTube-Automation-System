from __future__ import annotations

import asyncio
from typing import Any

from src.application.orchestrators.master_orchestrator import YouTubeMasterOrchestrator
from src.application.workflow.local_store import LocalRunStore
from src.application.workflow.simulation import MaxDryRunSimulation
from src.infrastructure.persistence.database import get_db_context
from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import VideoRepositoryImpl
from src.infrastructure.persistence.repositories.workflow_repository_impl import (
    WorkflowRepositoryImpl,
)


async def analyze_wait(video_id: str) -> dict[str, Any]:
    async with get_db_context() as session:
        orchestrator = YouTubeMasterOrchestrator(
            video_repo=VideoRepositoryImpl(session),
            workflow_repo=WorkflowRepositoryImpl(session),
            publication_repo=PublicationRepositoryImpl(session),
        )
        run = await orchestrator.ingest(video_id)
        execution = await orchestrator.run_until_review(run.run_id)
        await session.commit()
        return {
            "run_id": execution.run.run_id,
            "video_id": execution.run.video_id,
            "state": execution.run.current_state.value,
            "artifacts": [artifact.model_dump(mode="json") for artifact in execution.artifacts],
            "actions": execution.actions,
        }


async def analysis_status(video_id: str) -> dict[str, Any]:
    async with get_db_context() as session:
        orchestrator = YouTubeMasterOrchestrator(
            video_repo=VideoRepositoryImpl(session),
            workflow_repo=WorkflowRepositoryImpl(session),
            publication_repo=PublicationRepositoryImpl(session),
        )
        run = await orchestrator.latest_run(video_id)
        if run is None:
            raise ValueError(f"No workflow run found for {video_id}")
        status = await orchestrator.status(run.run_id)
        await session.commit()
        return status


async def approve(video_id: str, approved_by: str) -> dict[str, Any]:
    async with get_db_context() as session:
        orchestrator = YouTubeMasterOrchestrator(
            video_repo=VideoRepositoryImpl(session),
            workflow_repo=WorkflowRepositoryImpl(session),
            publication_repo=PublicationRepositoryImpl(session),
        )
        run = await orchestrator.latest_run(video_id)
        if run is None:
            raise ValueError(f"No workflow run found for {video_id}")
        decision = await orchestrator.approve(run.run_id, approved_by)
        await session.commit()
        return decision.model_dump(mode="json")


# NOTE (ERR-WS09-002 corrective fix): a `publish()` helper used to live here,
# delegating to YouTubeMasterOrchestrator.publish(), which fabricated a
# PublicationResult(status="PUBLISHED") without ever calling the YouTube API.
# It has been removed. The real, verified publish flow is
# src.interfaces.cli.main._publish_approved_metadata, wired to the `publish`
# CLI command / `make publish`, which performs a genuine YouTubeClient call
# and remote verification before reporting success.


async def retry(video_id: str) -> dict[str, Any]:
    async with get_db_context() as session:
        orchestrator = YouTubeMasterOrchestrator(
            video_repo=VideoRepositoryImpl(session),
            workflow_repo=WorkflowRepositoryImpl(session),
            publication_repo=PublicationRepositoryImpl(session),
        )
        latest = await orchestrator.latest_run(video_id)
        if latest is None:
            raise ValueError(f"No workflow run found for {video_id}")
        run = await orchestrator.retry(latest.run_id)
        await session.commit()
        return run.model_dump(mode="json")


async def audit(video_id: str) -> dict[str, Any]:
    async with get_db_context() as session:
        orchestrator = YouTubeMasterOrchestrator(
            video_repo=VideoRepositoryImpl(session),
            workflow_repo=WorkflowRepositoryImpl(session),
            publication_repo=PublicationRepositoryImpl(session),
        )
        run = await orchestrator.latest_run(video_id)
        if run is None:
            raise ValueError(f"No workflow run found for {video_id}")
        report = await orchestrator.audit(run.run_id)
        await session.commit()
        return report


async def approval_for_run(run_id: str) -> dict[str, Any] | None:
    async with get_db_context() as session:
        workflow_repo = WorkflowRepositoryImpl(session)
        approval = await workflow_repo.latest_approval(run_id)
        await session.commit()
        return approval.model_dump(mode="json") if approval else None


def run_sync(coro):
    return asyncio.run(coro)


def simulate_max(
    duration_ms: int, run_id: str | None = None, store_root: str | None = None
) -> dict[str, Any]:
    bundle = MaxDryRunSimulation().run(duration_ms)
    result = {
        "status": bundle.status,
        "stages": list(bundle.stages),
        "tasks": list(bundle.task_results),
        "release_id": bundle.release_id,
        "remote_writes": bundle.remote_writes,
    }
    if run_id:
        path = LocalRunStore(store_root or ".youtube-automation/runs").save(run_id, result)
        result["local_run_file"] = str(path)
    return result
