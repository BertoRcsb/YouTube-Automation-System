from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.application.services.approval_policy import AutoApprovalPolicy
from src.application.services.evidence_aggregator import (
    CollectedEvidenceProviders,
    EvidenceAggregator,
)
from src.application.use_cases.autonomous_publish import AutonomousPublishUseCase
from src.domain.entities.evidence import (
    EvidenceBundle,
    EvidenceRecord,
    EvidenceSource,
    EvidenceStatus,
    OptimizationLevel,
)

pytestmark = pytest.mark.unit


@dataclass
class FakeProvider:
    record: EvidenceRecord

    async def collect(self, video_id: str) -> EvidenceRecord:
        return self.record


class TestEvidenceAggregator:
    @pytest.mark.asyncio
    async def test_degrades_to_multi_source_when_vidiq_missing(self):
        providers = CollectedEvidenceProviders(
            youtube_metadata=FakeProvider(
                EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_METADATA,
                    status=EvidenceStatus.AVAILABLE,
                    video_id="abc",
                    confidence=0.8,
                )
            ),
            youtube_search=FakeProvider(
                EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_SEARCH,
                    status=EvidenceStatus.AVAILABLE,
                    video_id="abc",
                    confidence=0.75,
                )
            ),
        )
        bundle = await EvidenceAggregator(providers).aggregate("abc", requested_level=OptimizationLevel.MAX)
        assert bundle.effective_level == OptimizationLevel.MULTI_SOURCE
        assert bundle.by_source(EvidenceSource.VIDIQ_VIDEO_WATCH).status == EvidenceStatus.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_no_fabricated_evidence_for_missing_provider(self):
        bundle = await EvidenceAggregator(CollectedEvidenceProviders()).aggregate(
            "abc", requested_level=OptimizationLevel.RECOVERY
        )
        assert all(record.status == EvidenceStatus.UNAVAILABLE for record in bundle.records)


class TestAutoApprovalPolicy:
    def test_pass_and_block(self):
        bundle = EvidenceBundle(
            video_id="abc",
            records=[
                EvidenceRecord(
                    source=EvidenceSource.YOUTUBE_METADATA,
                    status=EvidenceStatus.AVAILABLE,
                    video_id="abc",
                    confidence=0.9,
                )
            ],
        )
        assert AutoApprovalPolicy(min_confidence=0.7).evaluate(bundle) == "AUTO_APPROVED"
        assert AutoApprovalPolicy(min_confidence=0.95).evaluate(bundle) == "BLOCKED"


class TestAutonomousPublishUseCase:
    @pytest.mark.asyncio
    async def test_writes_snapshot_and_changeset(self, tmp_path):
        use_case = AutonomousPublishUseCase(storage_path=str(tmp_path))
        result = await use_case.execute("abc")
        assert result.snapshot_path is not None
        assert result.changeset_path is not None
        assert "VIDEO" in result.summary
        assert (tmp_path / "changesets" / "abc_snapshot.json").exists()
        assert (tmp_path / "changesets" / "abc_changeset.json").exists()
