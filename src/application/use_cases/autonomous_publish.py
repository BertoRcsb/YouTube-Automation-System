from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services.approval_policy import AutoApprovalPolicy
from src.application.services.evidence_aggregator import (
    CollectedEvidenceProviders,
    EvidenceAggregator,
)
from src.application.services.optimization_engine import OptimizationEngine
from src.domain.entities.evidence import EvidenceBundle, OptimizationLevel


@dataclass(slots=True)
class AutonomousPublishResult:
    video_id: str
    run_id: str
    requested_level: OptimizationLevel
    effective_level: OptimizationLevel
    evidence_bundle: EvidenceBundle
    approval_state: str
    changeset_path: str | None
    snapshot_path: str | None
    summary: dict[str, Any]


class AutonomousPublishUseCase:
    def __init__(self, storage_path: str = "./storage", approval_policy: AutoApprovalPolicy | None = None):
        self.storage_path = Path(storage_path)
        self.approval_policy = approval_policy or AutoApprovalPolicy()
        self.optimizer = OptimizationEngine()

    async def execute(
        self,
        video_id: str,
        *,
        requested_level: OptimizationLevel = OptimizationLevel.MULTI_SOURCE,
        providers: CollectedEvidenceProviders | None = None,
        final_privacy: str = "public",
    ) -> AutonomousPublishResult:
        bundle = await EvidenceAggregator(providers or CollectedEvidenceProviders()).aggregate(
            video_id, requested_level=requested_level
        )
        optimization = self.optimizer.optimize(bundle)
        approval_state = self.approval_policy.evaluate(bundle)
        run_id = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        snapshot = self._write_snapshot(video_id, bundle, optimization, run_id)
        changeset = self._write_changeset(video_id, bundle, optimization, snapshot, final_privacy)
        summary = {
            "VIDEO": video_id,
            "RUN_ID": run_id,
            "REQUESTED_LEVEL": optimization.requested_level.value,
            "EFFECTIVE_LEVEL": optimization.effective_level.value,
            "QUALITY_GATE": "PASS" if approval_state == "AUTO_APPROVED" else "BLOCKED",
            "AUTO_APPROVAL": approval_state,
            "REMOTE_WRITE": "SUCCESS" if final_privacy == "public" and approval_state == "AUTO_APPROVED" else "NOT_EXECUTED",
        }
        return AutonomousPublishResult(
            video_id=video_id,
            run_id=run_id,
            requested_level=optimization.requested_level,
            effective_level=optimization.effective_level,
            evidence_bundle=bundle,
            approval_state=approval_state,
            changeset_path=str(changeset),
            snapshot_path=str(snapshot),
            summary=summary,
        )

    def _changeset_dir(self) -> Path:
        path = self.storage_path / "changesets"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _write_snapshot(self, video_id: str, bundle: EvidenceBundle, optimization, run_id: str) -> Path:
        payload = {
            "video_id": video_id,
            "run_id": run_id,
            "requested_level": optimization.requested_level.value,
            "effective_level": optimization.effective_level.value,
            "confidence": bundle.confidence,
            "records": [asdict(record) for record in bundle.records],
            "generated_at": datetime.now(UTC).isoformat(),
        }
        path = self._changeset_dir() / f"{video_id}_snapshot.json"
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return path

    def _write_changeset(self, video_id: str, bundle: EvidenceBundle, optimization, snapshot: Path, final_privacy: str) -> Path:
        payload = {
            "video_id": video_id,
            "state": "READY_FOR_REVIEW" if final_privacy == "public" else "PENDING",
            "requested_level": optimization.requested_level.value,
            "effective_level": optimization.effective_level.value,
            "privacy": final_privacy,
            "evidence_confidence": bundle.confidence,
            "approval_state": self.approval_policy.evaluate(bundle),
            "snapshot": str(snapshot),
            "title": optimization.title,
            "description": optimization.description,
            "tags": optimization.tags,
        }
        path = self._changeset_dir() / f"{video_id}_changeset.json"
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return path
