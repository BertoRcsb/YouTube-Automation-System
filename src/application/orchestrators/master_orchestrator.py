from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.agents.master_agents import (
    CompetitorIntelligenceAgent,
    ContentStrategyAgent,
    NicheResearchAgent,
    QualityAuditor,
    SEOArchitectAgent,
    ShortsAgent,
    StoryEditAgent,
    ThumbnailCandidateAgent,
    ThumbnailConceptAgent,
    ThumbnailEvaluationAgent,
    ThumbnailResearchAgent,
    VideoForensicsAgent,
)
from src.application.services.idempotency import stable_hash
from src.application.services.workflow_state_machine import (
    InvalidStateTransition,
    validate_transition,
)
from src.application.workflow.config import DEFAULT_WORKFLOW_CONFIG, WorkflowConfig
from src.application.workflow.contracts import (
    AgentTaskInput,
    ApprovalDecision,
    EvidenceRecord,
    LearningReport,
    PerformanceSnapshot,
    WorkflowArtifact,
    WorkflowRunRecord,
)
from src.application.workflow.gates import ArtifactGate
from src.application.workflow.task_registry import task_spec_for
from src.application.workflow.spec_compiler import WorkflowSpecCompiler
from src.application.orchestrators.subagent_executor import SubagentExecutor
from src.application.workflow.parallel_agents import AgentTask, ParallelSubagentRunner
from src.domain.enums.workflow_state import WorkflowState
from src.infrastructure.persistence.repositories.publication_repository_impl import (
    PublicationRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import VideoRepositoryImpl
from src.infrastructure.persistence.repositories.workflow_repository_impl import (
    WorkflowRepositoryImpl,
)


class WorkflowGateError(Exception):
    pass


class ApprovalGateError(WorkflowGateError):
    pass


class PublicationGateError(WorkflowGateError):
    pass


@dataclass(slots=True)
class WorkflowExecution:
    run: WorkflowRunRecord
    artifacts: list[WorkflowArtifact]
    evidences: list[EvidenceRecord]
    actions: list[str]


class YouTubeMasterOrchestrator:
    """Deterministic stateful workflow controller.

    The orchestrator is the only component that mutates the workflow state.
    Agents only emit typed artifacts and task results.
    """

    def __init__(
        self,
        *,
        video_repo: VideoRepositoryImpl,
        workflow_repo: WorkflowRepositoryImpl,
        publication_repo: PublicationRepositoryImpl | None = None,
        config: WorkflowConfig | None = None,
        video_forensics_agent: VideoForensicsAgent | None = None,
        niche_research_agent: NicheResearchAgent | None = None,
        competitor_agent: CompetitorIntelligenceAgent | None = None,
        content_strategy_agent: ContentStrategyAgent | None = None,
        story_edit_agent: StoryEditAgent | None = None,
        seo_agent: SEOArchitectAgent | None = None,
        thumbnail_research_agent: ThumbnailResearchAgent | None = None,
        thumbnail_concept_agent: ThumbnailConceptAgent | None = None,
        thumbnail_candidate_agent: ThumbnailCandidateAgent | None = None,
        thumbnail_evaluation_agent: ThumbnailEvaluationAgent | None = None,
        shorts_agent: ShortsAgent | None = None,
        quality_auditor: QualityAuditor | None = None,
        artifact_gate: ArtifactGate | None = None,
        subagent_executor: SubagentExecutor | None = None,
    ):
        self.video_repo = video_repo
        self.workflow_repo = workflow_repo
        self.publication_repo = publication_repo
        self.config = config or DEFAULT_WORKFLOW_CONFIG
        self.video_forensics_agent = video_forensics_agent or VideoForensicsAgent()
        self.niche_research_agent = niche_research_agent or NicheResearchAgent()
        self.competitor_agent = competitor_agent or CompetitorIntelligenceAgent()
        self.content_strategy_agent = content_strategy_agent or ContentStrategyAgent()
        self.story_edit_agent = story_edit_agent or StoryEditAgent()
        self.seo_agent = seo_agent or SEOArchitectAgent()
        self.thumbnail_research_agent = thumbnail_research_agent or ThumbnailResearchAgent()
        self.thumbnail_concept_agent = thumbnail_concept_agent or ThumbnailConceptAgent()
        self.thumbnail_candidate_agent = thumbnail_candidate_agent or ThumbnailCandidateAgent()
        self.thumbnail_evaluation_agent = thumbnail_evaluation_agent or ThumbnailEvaluationAgent()
        self.shorts_agent = shorts_agent or ShortsAgent()
        self.quality_auditor = quality_auditor or QualityAuditor()
        self.artifact_gate = artifact_gate or ArtifactGate()
        self.subagent_executor = subagent_executor or SubagentExecutor()
        self.parallel_runner = ParallelSubagentRunner(
            {
                "niche_research": lambda payload: self.subagent_executor.execute(
                    self.niche_research_agent, payload["task"], video=payload["video"]
                ),
                "competitor_intelligence": lambda payload: self.subagent_executor.execute(
                    self.competitor_agent, payload["task"], video=payload["video"]
                ),
            },
            max_workers=self.config.max_ai_concurrency,
        )

    async def ingest(self, video_id: str) -> WorkflowRunRecord:
        video = await self._resolve_video(video_id)
        spec_path = Path(__file__).resolve().parents[3] / "config" / "workflows" / "youtube_max_v1.yaml"
        _, spec_hash = WorkflowSpecCompiler().compile(spec_path)
        run = WorkflowRunRecord(
            video_id=str(video.id.value),
            youtube_video_id=video.youtube_video_id,
            current_state=WorkflowState.INGESTED,
            status="ACTIVE",
            context={"source": video.source, "title": video.title.value, "spec_hash": spec_hash},
        )
        await self.workflow_repo.upsert_run(run)
        await self.workflow_repo.append_audit_event(
            run_id=run.run_id,
            video_id=run.video_id,
            event_type="INGESTED",
            payload={"source": video.source, "youtube_video_id": video.youtube_video_id},
        )
        return run

    async def latest_run(self, video_id: str) -> WorkflowRunRecord | None:
        video = await self._resolve_video(video_id)
        runs = await self.workflow_repo.list_runs(str(video.id.value))
        if not runs:
            return None
        runs.sort(key=lambda item: (item.updated_at, item.created_at))
        return runs[-1]

    async def run_until_review(self, run_id: str) -> WorkflowExecution:
        run = await self._require_run(run_id)
        artifacts = await self.workflow_repo.list_artifacts(run_id)
        evidences = await self.workflow_repo.list_evidence(run_id)
        actions: list[str] = []

        while run.current_state not in {
            WorkflowState.AWAITING_HUMAN_APPROVAL,
            WorkflowState.APPROVED,
            WorkflowState.PUBLISHED,
            WorkflowState.MEASURING,
            WorkflowState.LEARNED,
            WorkflowState.BLOCKED,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }:
            run, step_artifacts, step_evidence, step_action = await self.advance(run)
            artifacts.extend(step_artifacts)
            evidences.extend(step_evidence)
            actions.append(step_action)

        return WorkflowExecution(run=run, artifacts=artifacts, evidences=evidences, actions=actions)

    async def advance(self, run: WorkflowRunRecord) -> tuple[WorkflowRunRecord, list[WorkflowArtifact], list[EvidenceRecord], str]:
        if run.current_state == WorkflowState.RETRYING:
            retry_state = run.context.get("retry_state")
            if not isinstance(retry_state, str):
                raise WorkflowGateError("Retry target is missing")
            target = WorkflowState(retry_state)
            validate_transition(run.current_state, target)
            run = run.model_copy(
                update={"current_state": target, "updated_at": datetime.now(UTC)}
            )
            await self.workflow_repo.upsert_run(run)
        validate_transition(run.current_state, self._next_state(run.current_state))
        current_video = await self._resolve_video(run.youtube_video_id)
        artifacts: list[WorkflowArtifact] = []
        evidences: list[EvidenceRecord] = []
        action = run.current_state.value

        if run.current_state == WorkflowState.INGESTED:
            updated = run.model_copy(
                update={
                    "current_state": WorkflowState.MEDIA_VALIDATED,
                    "state_version": run.state_version + 1,
                    "updated_at": datetime.now(UTC),
                    "context": {**run.context, "media_validated": True},
                }
            )
            await self.workflow_repo.upsert_run(updated)
            await self.workflow_repo.append_audit_event(
                run_id=run.run_id,
                video_id=run.video_id,
                event_type="MEDIA_VALIDATED",
                payload={"source": current_video.source},
            )
            return updated, artifacts, evidences, "validate_media"

        updated, step_artifacts, step_evidences, action = await self._build_step_artifact(
            run, current_video
        )
        artifacts.extend(step_artifacts)
        evidences.extend(step_evidences)
        return updated, artifacts, evidences, action

    async def approve(self, run_id: str, approved_by: str, notes: str | None = None) -> ApprovalDecision:
        run = await self._require_run(run_id)
        if run.current_state != WorkflowState.AWAITING_HUMAN_APPROVAL:
            raise ApprovalGateError(f"Approval only allowed from {WorkflowState.AWAITING_HUMAN_APPROVAL.value}")

        artifacts = await self.workflow_repo.list_artifacts(run_id)
        manifest_hash = stable_hash(
            {
                "run_id": run_id,
                "artifact_ids": [artifact.artifact_id for artifact in artifacts],
                "artifact_types": [artifact.artifact_type for artifact in artifacts],
                "state_version": run.state_version,
            }
        )
        decision = ApprovalDecision(
            run_id=run_id,
            video_id=run.video_id,
            approved_by=approved_by,
            approved_artifact_ids=tuple(artifact.artifact_id for artifact in artifacts),
            manifest_hash=manifest_hash,
            notes=notes,
        )
        await self.workflow_repo.save_approval(decision)
        await self.workflow_repo.append_audit_event(
            run_id=run_id,
            video_id=run.video_id,
            event_type="APPROVED",
            payload={"approved_by": approved_by, "manifest_hash": manifest_hash},
        )
        updated = run.model_copy(
            update={
                "current_state": WorkflowState.APPROVED,
                "state_version": run.state_version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        await self.workflow_repo.upsert_run(updated)
        return decision

    # NOTE (ERR-WS09-002 corrective fix): this orchestrator previously exposed
    # a `publish()` method that constructed a PUBLISHED PublicationResult
    # and flipped the run to WorkflowState.PUBLISHED WITHOUT ever calling the
    # YouTube API (no YouTubeClient/youtube_gateway/upload_video usage anywhere
    # in this module). That method has been removed entirely: it fabricated
    # publication success. The real, verified publish path lives in
    # src.interfaces.cli.main._publish_approved_metadata (invoked by the
    # `publish` CLI command / `make publish`), which performs an actual
    # videos.update call via YouTubeClient and verifies the remote state
    # before ever reporting "VERIFIED". Do not reintroduce a publish() here
    # unless it is wired to a real YouTubeClient call and real verification.

    async def measure(self, run_id: str) -> list[PerformanceSnapshot]:
        run = await self._require_run(run_id)
        snapshots: list[PerformanceSnapshot] = []
        for period in self.config.analytics_periods:
            snapshot = PerformanceSnapshot(
                run_id=run_id,
                video_id=run.video_id,
                period_label=period,
                metrics={"impressions": 0, "ctr": 0.0, "views": 0},
            )
            await self.workflow_repo.save_snapshot(snapshot)
            snapshots.append(snapshot)
        updated = run.model_copy(
            update={
                "current_state": WorkflowState.MEASURING,
                "state_version": run.state_version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        await self.workflow_repo.upsert_run(updated)
        return snapshots

    async def learn(self, run_id: str) -> LearningReport:
        run = await self._require_run(run_id)
        report = LearningReport(
            run_id=run_id,
            video_id=run.video_id,
            hypothesis="Thumbnail and title synergy improves qualified clicks",
            expected_effect="Better CTR with stable retention",
            observed_metrics={"ctr": 0.0, "watch_time": 0.0},
            confidence=0.5,
            result="INCONCLUSIVE",
        )
        await self.workflow_repo.save_learning(report)
        updated = run.model_copy(
            update={
                "current_state": WorkflowState.LEARNED,
                "state_version": run.state_version + 1,
                "updated_at": datetime.now(UTC),
                "completed_at": datetime.now(UTC),
            }
        )
        await self.workflow_repo.upsert_run(updated)
        return report

    async def status(self, run_id: str) -> dict[str, Any]:
        run = await self._require_run(run_id)
        artifacts = await self.workflow_repo.list_artifacts(run_id)
        evidences = await self.workflow_repo.list_evidence(run_id)
        approval = await self.workflow_repo.latest_approval(run_id)
        publication = await self.workflow_repo.latest_publication(run_id)
        return {
            "run": run.model_dump(mode="json"),
            "artifact_count": len(artifacts),
            "evidence_count": len(evidences),
            "approval": approval.model_dump(mode="json") if approval else None,
            "publication": publication.model_dump(mode="json") if publication else None,
        }

    async def audit(self, run_id: str) -> dict[str, Any]:
        run = await self._require_run(run_id)
        artifacts = await self.workflow_repo.list_artifacts(run_id)
        evidences = await self.workflow_repo.list_evidence(run_id)
        return {
            "run_id": run_id,
            "state": run.current_state.value,
            "artifacts": [artifact.model_dump(mode="json") for artifact in artifacts],
            "evidences": [evidence.model_dump(mode="json") for evidence in evidences],
        }

    async def retry(self, run_id: str) -> WorkflowRunRecord:
        run = await self._require_run(run_id)
        updated = run.model_copy(
            update={
                "current_state": WorkflowState.RETRYING,
                "attempt": run.attempt + 1,
                "state_version": run.state_version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        await self.workflow_repo.upsert_run(updated)
        await self.workflow_repo.append_audit_event(
            run_id=run_id,
            video_id=run.video_id,
            event_type="RETRYING",
            payload={"attempt": updated.attempt},
        )
        return updated

    async def _build_step_artifact(
        self, run: WorkflowRunRecord, video: Any
    ) -> tuple[WorkflowRunRecord, list[WorkflowArtifact], list[EvidenceRecord], str]:
        previous_artifact_ids = [artifact.artifact_id for artifact in await self.workflow_repo.list_artifacts(run.run_id)]
        step_context: dict[str, Any] = {
            "run_id": run.run_id,
            "video_id": run.video_id,
            "agent_name": task_spec_for(run.current_state).agent_name if run.current_state in {
                WorkflowState.MEDIA_VALIDATED, WorkflowState.RESEARCH_COMPLETE,
                WorkflowState.CONTENT_STRATEGY_READY, WorkflowState.EDIT_PLAN_READY,
                WorkflowState.SEO_READY, WorkflowState.THUMBNAIL_RESEARCH_READY,
                WorkflowState.THUMBNAIL_CONCEPTS_READY, WorkflowState.THUMBNAIL_READY,
                WorkflowState.SHORTS_READY, WorkflowState.QUALITY_AUDIT_PASSED,
            } else "master_orchestrator",
            "task_type": task_spec_for(run.current_state).task_type if run.current_state in {
                WorkflowState.MEDIA_VALIDATED, WorkflowState.RESEARCH_COMPLETE,
                WorkflowState.CONTENT_STRATEGY_READY, WorkflowState.EDIT_PLAN_READY,
                WorkflowState.SEO_READY, WorkflowState.THUMBNAIL_RESEARCH_READY,
                WorkflowState.THUMBNAIL_CONCEPTS_READY, WorkflowState.THUMBNAIL_READY,
                WorkflowState.SHORTS_READY, WorkflowState.QUALITY_AUDIT_PASSED,
            } else run.current_state.value.lower(),
            "inputs": dict(run.context),
            "constraints": {},
            "previous_artifact_ids": previous_artifact_ids,
            "allowed_tools": [],
            "attempt": run.attempt,
        }

        if run.current_state == WorkflowState.MEDIA_VALIDATED:
            output = self.subagent_executor.execute(self.video_forensics_agent, AgentTaskInput(**step_context), video=self._video_dict(video))
            next_state = WorkflowState.VIDEO_ANALYZED
        elif run.current_state == WorkflowState.VIDEO_ANALYZED:
            parallel_payload = {"task": AgentTaskInput(**step_context), "video": self._video_dict(video)}
            parallel_results = self.parallel_runner.run([
                AgentTask("research", "niche_research", payload=parallel_payload),
                AgentTask("competitor", "competitor_intelligence", payload=parallel_payload),
            ])
            failed = [result for result in parallel_results if result.status != "PASSED"]
            if failed:
                raise WorkflowGateError(
                    "parallel analysis failed: " + "; ".join(result.error or result.task_id for result in failed)
                )
            research = parallel_results[0].output
            competitor = parallel_results[1].output
            await self.workflow_repo.append_artifact(research.artifact)
            await self.workflow_repo.append_artifact(competitor.artifact)
            await self.workflow_repo.append_audit_event(
                run_id=run.run_id,
                video_id=run.video_id,
                event_type="RESEARCH_COMPLETE",
                payload={"artifacts": [research.artifact.artifact_id, competitor.artifact.artifact_id]},
            )
            updated = run.model_copy(
                update={
                    "current_state": WorkflowState.RESEARCH_COMPLETE,
                    "state_version": run.state_version + 1,
                    "updated_at": datetime.now(UTC),
                }
            )
            await self.workflow_repo.upsert_run(updated)
            return updated, [research.artifact, competitor.artifact], [], "research"
        elif run.current_state == WorkflowState.RESEARCH_COMPLETE:
            research_payload = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "RESEARCH_REPORT")
            output = self.subagent_executor.execute(self.content_strategy_agent,
                AgentTaskInput(**step_context),
                video=self._video_dict(video),
                research=research_payload,
            )
            next_state = WorkflowState.CONTENT_STRATEGY_READY
        elif run.current_state == WorkflowState.CONTENT_STRATEGY_READY:
            strategy = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "CONTENT_STRATEGY")
            video_map = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "VIDEO_MAP")
            output = self.subagent_executor.execute(self.story_edit_agent,
                AgentTaskInput(**step_context),
                video_map=video_map,
                strategy=strategy,
            )
            next_state = WorkflowState.EDIT_PLAN_READY
        elif run.current_state == WorkflowState.EDIT_PLAN_READY:
            strategy = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "CONTENT_STRATEGY")
            output = self.subagent_executor.execute(self.seo_agent,
                AgentTaskInput(**step_context),
                video=self._video_dict(video),
                strategy=strategy,
            )
            next_state = WorkflowState.SEO_READY
        elif run.current_state == WorkflowState.SEO_READY:
            research_payload = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "RESEARCH_REPORT")
            output = self.subagent_executor.execute(self.thumbnail_research_agent,
                AgentTaskInput(**step_context),
                video=self._video_dict(video),
                research=research_payload,
            )
            next_state = WorkflowState.THUMBNAIL_RESEARCH_READY
        elif run.current_state == WorkflowState.THUMBNAIL_RESEARCH_READY:
            research_payload = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "THUMBNAIL_RESEARCH")
            output = self.subagent_executor.execute(self.thumbnail_concept_agent,
                AgentTaskInput(**step_context),
                video=self._video_dict(video),
                research=research_payload,
            )
            next_state = WorkflowState.THUMBNAIL_CONCEPTS_READY
        elif run.current_state == WorkflowState.THUMBNAIL_CONCEPTS_READY:
            concepts = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "THUMBNAIL_CONCEPTS")
            output = self.subagent_executor.execute(self.thumbnail_candidate_agent,
                AgentTaskInput(**step_context),
                concepts=concepts,
            )
            next_state = WorkflowState.THUMBNAIL_READY
        elif run.current_state == WorkflowState.THUMBNAIL_READY:
            candidate = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "THUMBNAIL_CANDIDATES")
            title = self._extract_title_from_seo(self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "SEO_PLAN")) or video.title.value
            output = self.subagent_executor.execute(self.thumbnail_evaluation_agent,
                AgentTaskInput(**step_context),
                candidate=candidate,
                title=title,
            )
            next_state = WorkflowState.SHORTS_READY
        elif run.current_state == WorkflowState.SHORTS_READY:
            edit_plan = self._select_artifact_payload(await self.workflow_repo.list_artifacts(run.run_id), "EDIT_PLAN")
            output = self.subagent_executor.execute(self.shorts_agent, AgentTaskInput(**step_context), edit_plan=edit_plan)
            next_state = WorkflowState.QUALITY_AUDIT_PASSED
        elif run.current_state == WorkflowState.QUALITY_AUDIT_PASSED:
            artifacts = [artifact.model_dump(mode="json") for artifact in await self.workflow_repo.list_artifacts(run.run_id)]
            output = self.subagent_executor.execute(self.quality_auditor, AgentTaskInput(**step_context), artifacts=artifacts)
            next_state = WorkflowState.AWAITING_HUMAN_APPROVAL
        else:
            raise InvalidStateTransition(f"Unhandled state {run.current_state.value}")

        artifact = output.artifact
        await self.workflow_repo.append_agent_run(AgentTaskInput(**step_context), output.result)
        decision = self.artifact_gate.evaluate(artifact, output.result, next_state.value)
        if not decision.passed:
            retry_count = run.attempt
            if retry_count >= self.config.default_retry_count:
                blocked = run.model_copy(
                    update={
                        "current_state": WorkflowState.BLOCKED,
                        "status": "BLOCKED",
                        "blocking_reason": "; ".join(decision.reasons),
                        "state_version": run.state_version + 1,
                        "updated_at": datetime.now(UTC),
                    }
                )
                await self.workflow_repo.upsert_run(blocked)
                await self.workflow_repo.append_audit_event(
                    run_id=run.run_id, video_id=run.video_id, event_type="GATE_BLOCKED",
                    payload={"state": next_state.value, "reasons": list(decision.reasons)},
                )
                return blocked, [], [], "gate_blocked"
            retry = run.model_copy(
                update={
                    "current_state": WorkflowState.RETRYING,
                    "attempt": retry_count + 1,
                    "state_version": run.state_version + 1,
                    "updated_at": datetime.now(UTC),
                    "last_error": "; ".join(decision.reasons),
                    "context": {**run.context, "retry_state": run.current_state.value},
                }
            )
            await self.workflow_repo.upsert_run(retry)
            await self.workflow_repo.append_audit_event(
                run_id=run.run_id, video_id=run.video_id, event_type="GATE_REJECTED",
                payload={"state": next_state.value, "reasons": list(decision.reasons), "attempt": retry.attempt},
            )
            return retry, [], [], "gate_retry"
        await self.workflow_repo.append_artifact(artifact)
        await self.workflow_repo.append_audit_event(
            run_id=run.run_id,
            video_id=run.video_id,
            event_type=next_state.value,
            payload={"artifact_id": artifact.artifact_id, "artifact_type": artifact.artifact_type},
        )
        updated = run.model_copy(
            update={
                "current_state": next_state,
                "state_version": run.state_version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        await self.workflow_repo.upsert_run(updated)
        return updated, [artifact], [], next_state.value

    async def _require_run(self, run_id: str) -> WorkflowRunRecord:
        run = await self.workflow_repo.get_run(run_id)
        if run is None:
            raise WorkflowGateError(f"Workflow run not found: {run_id}")
        return run

    async def _resolve_video(self, video_id: str):
        try:
            from uuid import UUID

            internal = UUID(video_id)
            video = await self.video_repo.find_by_id(internal)
            if video is None:
                raise WorkflowGateError(f"Video not found: {video_id}")
            return video
        except ValueError:
            video = await self.video_repo.find_by_youtube_id(video_id)
            if video is None:
                raise WorkflowGateError(f"Video not found: {video_id}") from None
            return video

    @staticmethod
    def _video_dict(video: Any) -> dict[str, Any]:
        return {
            "id": str(video.id.value),
            "youtube_video_id": video.youtube_video_id,
            "title": video.title.value,
            "description": video.description,
            "source": video.source,
            "game": video.game,
            "duration_seconds": video.duration_seconds,
        }

    @staticmethod
    def _next_state(state: WorkflowState) -> WorkflowState:
        order = {
            WorkflowState.INGESTED: WorkflowState.MEDIA_VALIDATED,
            WorkflowState.MEDIA_VALIDATED: WorkflowState.VIDEO_ANALYZED,
            WorkflowState.VIDEO_ANALYZED: WorkflowState.RESEARCH_COMPLETE,
            WorkflowState.RESEARCH_COMPLETE: WorkflowState.CONTENT_STRATEGY_READY,
            WorkflowState.CONTENT_STRATEGY_READY: WorkflowState.EDIT_PLAN_READY,
            WorkflowState.EDIT_PLAN_READY: WorkflowState.SEO_READY,
            WorkflowState.SEO_READY: WorkflowState.THUMBNAIL_RESEARCH_READY,
            WorkflowState.THUMBNAIL_RESEARCH_READY: WorkflowState.THUMBNAIL_CONCEPTS_READY,
            WorkflowState.THUMBNAIL_CONCEPTS_READY: WorkflowState.THUMBNAIL_READY,
            WorkflowState.THUMBNAIL_READY: WorkflowState.SHORTS_READY,
            WorkflowState.SHORTS_READY: WorkflowState.QUALITY_AUDIT_PASSED,
            WorkflowState.QUALITY_AUDIT_PASSED: WorkflowState.AWAITING_HUMAN_APPROVAL,
        }
        return order.get(state, state)

    @staticmethod
    def _select_artifact_payload(artifacts: list[WorkflowArtifact], artifact_type: str) -> dict[str, Any]:
        for artifact in reversed(artifacts):
            if artifact.artifact_type == artifact_type:
                return artifact.payload
        return {}

    @staticmethod
    def _extract_title_from_seo(seo_payload: dict[str, Any]) -> str | None:
        titles = seo_payload.get("title_candidates") if isinstance(seo_payload, dict) else None
        if isinstance(titles, list) and titles:
            return str(titles[0])
        return None

    @staticmethod
    def _extract_description_from_seo(seo_payload: dict[str, Any]) -> str | None:
        if not isinstance(seo_payload, dict):
            return None
        description = seo_payload.get("description")
        return str(description) if description is not None else None
