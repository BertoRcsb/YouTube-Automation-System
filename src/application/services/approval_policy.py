from __future__ import annotations

from dataclasses import dataclass

from src.domain.entities.evidence import EvidenceBundle


@dataclass(slots=True)
class AutoApprovalPolicy:
    min_confidence: float = 0.70

    def evaluate(
        self,
        bundle: EvidenceBundle,
        *,
        no_mock: bool = True,
        no_fabricated_evidence: bool = True,
        video_identity_valid: bool = True,
        metadata_valid: bool = True,
        title_valid: bool = True,
        description_valid: bool = True,
        youtube_oauth_valid: bool = True,
        remote_snapshot_available: bool = True,
        no_critical_conflict: bool = True,
    ) -> str:
        ok = (
            no_mock
            and no_fabricated_evidence
            and video_identity_valid
            and metadata_valid
            and title_valid
            and description_valid
            and youtube_oauth_valid
            and remote_snapshot_available
            and no_critical_conflict
            and bundle.confidence >= self.min_confidence
        )
        return "AUTO_APPROVED" if ok else "BLOCKED"
