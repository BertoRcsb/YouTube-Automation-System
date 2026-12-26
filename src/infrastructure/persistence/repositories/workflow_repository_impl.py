from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.workflow.contracts import (
    AgentTaskInput,
    AgentTaskResult,
    ApprovalDecision,
    EvidenceRecord,
    EvidenceSourceType,
    LearningReport,
    PerformanceSnapshot,
    PublicationResult,
    WorkflowArtifact,
    WorkflowRunRecord,
)
from src.domain.enums.workflow_state import WorkflowState
from src.infrastructure.persistence.models.workflow_models import (
    WorkflowAgentRunModel,
    WorkflowApprovalModel,
    WorkflowArtifactModel,
    WorkflowAuditEventModel,
    WorkflowEvidenceModel,
    WorkflowIdempotencyModel,
    WorkflowLearningReportModel,
    WorkflowLockModel,
    WorkflowPerformanceSnapshotModel,
    WorkflowPublicationModel,
    WorkflowRunModel,
)


class WorkflowRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def upsert_run(self, run: WorkflowRunRecord) -> WorkflowRunRecord:
        model = WorkflowRunModel(
            run_id=run.run_id,
            video_id=run.video_id,
            youtube_video_id=run.youtube_video_id,
            current_state=run.current_state.value,
            state_version=run.state_version,
            status=run.status,
            attempt=run.attempt,
            blocking_reason=run.blocking_reason,
            last_error=run.last_error,
            lock_token=run.lock_token,
            context=run.context,
            created_at=run.created_at,
            updated_at=datetime.now(UTC),
            completed_at=run.completed_at,
        )
        await self.session.merge(model)
        await self.session.flush()
        return await self.get_run(run.run_id) or run

    async def get_run(self, run_id: str) -> WorkflowRunRecord | None:
        result = await self.session.execute(
            select(WorkflowRunModel).where(WorkflowRunModel.run_id == run_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return WorkflowRunRecord(
            run_id=model.run_id,
            video_id=model.video_id,
            youtube_video_id=model.youtube_video_id,
            current_state=WorkflowState(model.current_state),
            state_version=model.state_version,
            status=model.status,
            attempt=model.attempt,
            blocking_reason=model.blocking_reason,
            last_error=model.last_error,
            lock_token=model.lock_token,
            created_at=model.created_at,
            updated_at=model.updated_at,
            completed_at=model.completed_at,
            context=model.context or {},
        )

    async def list_runs(self, video_id: str) -> list[WorkflowRunRecord]:
        result = await self.session.execute(
            select(WorkflowRunModel).where(WorkflowRunModel.video_id == video_id)
        )
        return [self._run_model_to_entity(model) for model in result.scalars().all()]

    async def append_evidence(
        self, evidence: EvidenceRecord, run_id: str, video_id: str
    ) -> EvidenceRecord:
        model = WorkflowEvidenceModel(
            evidence_id=evidence.evidence_id,
            run_id=run_id,
            video_id=video_id,
            source_type=evidence.source_type.value,
            source_name=evidence.source_name,
            source_reference=evidence.source_reference,
            retrieved_at=evidence.retrieved_at,
            relevance_score=evidence.relevance_score,
            data=evidence.data,
            created_at=datetime.now(UTC),
        )
        self.session.add(model)
        await self.session.flush()
        return evidence

    async def list_evidence(self, run_id: str) -> list[EvidenceRecord]:
        result = await self.session.execute(
            select(WorkflowEvidenceModel).where(WorkflowEvidenceModel.run_id == run_id)
        )
        return [self._evidence_model_to_entity(model) for model in result.scalars().all()]

    async def append_artifact(self, artifact: WorkflowArtifact) -> WorkflowArtifact:
        model = WorkflowArtifactModel(
            artifact_id=artifact.artifact_id,
            run_id=artifact.run_id,
            video_id=artifact.video_id,
            artifact_type=artifact.artifact_type,
            version=artifact.version,
            schema_version=artifact.schema_version,
            source_agent=artifact.source_agent,
            payload=artifact.payload,
            evidence_ids=list(artifact.evidence_ids),
            created_at=artifact.created_at,
        )
        self.session.add(model)
        await self.session.flush()
        return artifact

    async def list_artifacts(self, run_id: str) -> list[WorkflowArtifact]:
        result = await self.session.execute(
            select(WorkflowArtifactModel).where(WorkflowArtifactModel.run_id == run_id)
        )
        return [self._artifact_model_to_entity(model) for model in result.scalars().all()]

    async def append_agent_run(self, input_: AgentTaskInput, result_: AgentTaskResult) -> None:
        model = WorkflowAgentRunModel(
            run_id=input_.run_id,
            video_id=input_.video_id,
            agent_name=input_.agent_name,
            task_type=input_.task_type,
            status=result_.status.value,
            attempt=input_.attempt,
            confidence=result_.confidence,
            artifact_id=result_.artifact_id,
            inputs=input_.inputs,
            outputs=result_.metrics,
            evidence_ids=list(result_.evidence_ids),
            warnings=list(result_.warnings),
            errors=list(result_.errors),
            metrics=result_.metrics,
            recommended_action=result_.recommended_action,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        self.session.add(model)
        await self.session.flush()

    async def append_audit_event(
        self,
        *,
        run_id: str,
        video_id: str,
        event_type: str,
        payload: dict[str, Any],
        source: str = "SYSTEM",
    ) -> None:
        self.session.add(
            WorkflowAuditEventModel(
                run_id=run_id,
                video_id=video_id,
                event_type=event_type,
                source=source,
                payload=payload,
                created_at=datetime.now(UTC),
            )
        )
        await self.session.flush()

    async def save_approval(self, decision: ApprovalDecision) -> ApprovalDecision:
        self.session.add(
            WorkflowApprovalModel(
                approval_id=decision.approval_id,
                run_id=decision.run_id,
                video_id=decision.video_id,
                approved_by=decision.approved_by,
                approved_at=decision.approved_at,
                approved_artifact_ids=list(decision.approved_artifact_ids),
                manifest_hash=decision.manifest_hash,
                notes=decision.notes,
                created_at=datetime.now(UTC),
            )
        )
        await self.session.flush()
        return decision

    async def latest_approval(self, run_id: str) -> ApprovalDecision | None:
        result = await self.session.execute(
            select(WorkflowApprovalModel)
            .where(WorkflowApprovalModel.run_id == run_id)
            .order_by(
                WorkflowApprovalModel.approved_at.desc(), WorkflowApprovalModel.created_at.desc()
            )
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return ApprovalDecision(
            approval_id=model.approval_id,
            run_id=model.run_id,
            video_id=model.video_id,
            approved_by=model.approved_by,
            approved_at=model.approved_at,
            approved_artifact_ids=tuple(model.approved_artifact_ids or ()),
            manifest_hash=model.manifest_hash,
            notes=model.notes,
        )

    async def save_publication(self, publication: PublicationResult) -> PublicationResult:
        self.session.add(
            WorkflowPublicationModel(
                publication_id=publication.publication_id,
                run_id=publication.run_id,
                video_id=publication.video_id,
                youtube_video_id=publication.youtube_video_id,
                publication_timestamp=publication.publication_timestamp,
                title=publication.title,
                description=publication.description,
                thumbnail=publication.thumbnail,
                visibility=publication.visibility,
                playlist=publication.playlist,
                status=publication.status,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )
        await self.session.flush()
        return publication

    async def latest_publication(self, run_id: str) -> PublicationResult | None:
        result = await self.session.execute(
            select(WorkflowPublicationModel).where(WorkflowPublicationModel.run_id == run_id)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return PublicationResult(
            publication_id=model.publication_id,
            run_id=model.run_id,
            video_id=model.video_id,
            youtube_video_id=model.youtube_video_id,
            publication_timestamp=model.publication_timestamp,
            title=model.title,
            description=model.description,
            thumbnail=model.thumbnail,
            visibility=model.visibility,
            playlist=model.playlist,
            status=model.status,
        )

    async def save_snapshot(self, snapshot: PerformanceSnapshot) -> PerformanceSnapshot:
        self.session.add(
            WorkflowPerformanceSnapshotModel(
                snapshot_id=snapshot.snapshot_id,
                run_id=snapshot.run_id,
                video_id=snapshot.video_id,
                period_label=snapshot.period_label,
                collected_at=snapshot.collected_at,
                metrics=snapshot.metrics,
                created_at=datetime.now(UTC),
            )
        )
        await self.session.flush()
        return snapshot

    async def save_learning(self, learning: LearningReport) -> LearningReport:
        self.session.add(
            WorkflowLearningReportModel(
                learning_id=learning.learning_id,
                run_id=learning.run_id,
                video_id=learning.video_id,
                hypothesis=learning.hypothesis,
                expected_effect=learning.expected_effect,
                observed_metrics=learning.observed_metrics,
                confidence=learning.confidence,
                result=learning.result,
                created_at=learning.created_at,
            )
        )
        await self.session.flush()
        return learning

    async def record_idempotency(
        self,
        key: str,
        *,
        run_id: str,
        operation: str,
        target: str,
        payload_hash: str,
        ttl_seconds: int = 3600,
    ) -> None:
        expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
        self.session.add(
            WorkflowIdempotencyModel(
                key=key,
                run_id=run_id,
                operation=operation,
                target=target,
                payload_hash=payload_hash,
                created_at=datetime.now(UTC),
                expires_at=expires_at,
            )
        )
        await self.session.flush()

    async def has_idempotency_key(self, key: str) -> bool:
        result = await self.session.execute(
            select(WorkflowIdempotencyModel.key).where(WorkflowIdempotencyModel.key == key)
        )
        return result.scalar_one_or_none() is not None

    async def acquire_lock(
        self, name: str, run_id: str, token: str, ttl_seconds: int = 300
    ) -> bool:
        existing = await self.session.get(WorkflowLockModel, name)
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=ttl_seconds)
        if existing and existing.expires_at > now and existing.token != token:
            return False
        self.session.add(
            WorkflowLockModel(
                name=name,
                token=token,
                run_id=run_id,
                acquired_at=now,
                expires_at=expires_at,
            )
        )
        await self.session.flush()
        return True

    async def release_lock(self, name: str, token: str) -> None:
        await self.session.execute(
            delete(WorkflowLockModel).where(
                WorkflowLockModel.name == name, WorkflowLockModel.token == token
            )
        )
        await self.session.flush()

    @staticmethod
    def _run_model_to_entity(model: WorkflowRunModel) -> WorkflowRunRecord:
        return WorkflowRunRecord(
            run_id=model.run_id,
            video_id=model.video_id,
            youtube_video_id=model.youtube_video_id,
            current_state=WorkflowState(model.current_state),
            state_version=model.state_version,
            status=model.status,
            attempt=model.attempt,
            blocking_reason=model.blocking_reason,
            last_error=model.last_error,
            lock_token=model.lock_token,
            created_at=model.created_at,
            updated_at=model.updated_at,
            completed_at=model.completed_at,
            context=model.context or {},
        )

    @staticmethod
    def _evidence_model_to_entity(model: WorkflowEvidenceModel) -> EvidenceRecord:
        return EvidenceRecord(
            evidence_id=model.evidence_id,
            source_type=EvidenceSourceType(model.source_type),
            source_name=model.source_name,
            source_reference=model.source_reference,
            retrieved_at=model.retrieved_at,
            data=model.data or {},
            relevance_score=model.relevance_score,
        )

    @staticmethod
    def _artifact_model_to_entity(model: WorkflowArtifactModel) -> WorkflowArtifact:
        return WorkflowArtifact(
            artifact_id=model.artifact_id,
            run_id=model.run_id,
            video_id=model.video_id,
            version=model.version,
            created_at=model.created_at,
            schema_version=model.schema_version,
            source_agent=model.source_agent,
            payload=model.payload or {},
            evidence_ids=tuple(model.evidence_ids or ()),
            artifact_type=model.artifact_type,
        )
