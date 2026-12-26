"""Test that gates require independent scorer provenance for artifact approval."""

from src.application.workflow.contracts import AgentTaskResult, SEOPlan
from src.application.workflow.gates import ArtifactGate
from src.domain.enums.agent_task_status import AgentTaskStatus


def test_seo_score_without_independent_scorer_provenance_blocks_gate():
    """
    An SEO artifact with a score but no provenance of an independent evaluator
    should NOT pass the gate, even if the score would normally pass.

    This prevents agents from self-certifying their own output by assigning themselves
    a passing score. Only scores with independent scorer provenance count.
    """
    gate = ArtifactGate()

    # Build a SEO artifact with score but NO provenance of independent evaluator
    artifact = SEOPlan(
        run_id="test-run",
        video_id="vid-1",
        source_agent="SEOArchitectAgent",  # The agent that generated this
        payload={
            "title_candidates": ["Test Title"],
            "description": "Test description",
            "tags": ["test"],
            "score": 85,  # Score from the generating agent - NOT independent
            "title_scoring": None,  # No independent scorer provided scores
        },
        evidence_ids=(),
    )

    result = AgentTaskResult(
        status=AgentTaskStatus.PASS,
        confidence=0.8,
        artifact_type="SEO_PLAN",
        artifact_id=artifact.artifact_id,
        evidence_ids=[],
        metrics={"score": 85},
        recommended_action="SEO_READY",
    )

    decision = gate.evaluate(artifact, result, "SEO_READY")

    # The gate should either:
    # 1. Reject it (decision.passed == False), OR
    # 2. Not consider the self-assigned score
    # But it MUST NOT pass solely because of self-assigned score
    assert not decision.passed or "self_assigned_score" in decision.reasons, (
        "Gate must not accept SEO artifact with self-assigned score (no independent scorer provenance). "
        f"Decision: {decision}"
    )


def test_seo_score_with_independent_scorer_provenance_passes():
    """
    An SEO artifact with a score backed by independent scorer provenance
    (e.g., in title_scoring list with different source_agent) SHOULD pass the gate.
    """
    gate = ArtifactGate()

    # Build a SEO artifact with scores from an independent evaluator
    artifact = SEOPlan(
        run_id="test-run",
        video_id="vid-1",
        source_agent="SEOArchitectAgent",
        payload={
            "title_candidates": ["Test Title"],
            "description": "Test description",
            "tags": ["test"],
            "title_scoring": [
                {
                    "candidate": "Test Title",
                    "score": 87,
                    "evaluator": "IndependentSEOEvaluator",  # Different evaluator
                }
            ],
        },
        evidence_ids=(),
    )

    result = AgentTaskResult(
        status=AgentTaskStatus.PASS,
        confidence=0.8,
        artifact_type="SEO_PLAN",
        artifact_id=artifact.artifact_id,
        evidence_ids=[],
        metrics={},
        recommended_action="SEO_READY",
    )

    decision = gate.evaluate(artifact, result, "SEO_READY")

    # This should pass because the score is from an independent evaluator
    # (not from SEOArchitectAgent itself)
    assert decision.passed, (
        f"Gate should accept SEO artifact with independent scorer. Decision: {decision}"
    )
