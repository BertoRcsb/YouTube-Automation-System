from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.application.workflow.contracts import AgentTaskResult, WorkflowArtifact
from src.domain.enums.agent_task_status import AgentTaskStatus


@dataclass(frozen=True, slots=True)
class GateDecision:
    passed: bool
    reasons: tuple[str, ...] = ()


class ArtifactGate:
    """Pure, deterministic validation for every agent boundary.

    Agents may propose content, but only this gate can authorize the
    orchestrator to advance the workflow.  It intentionally checks structure
    and invariants rather than subjective quality; subjective quality remains
    an explicit artifact produced by the quality-audit agent.
    """

    REQUIRED_TYPES: dict[str, str] = {
        "VIDEO_ANALYZED": "VIDEO_MAP",
        "CONTENT_STRATEGY_READY": "CONTENT_STRATEGY",
        "EDIT_PLAN_READY": "EDIT_PLAN",
        "SEO_READY": "SEO_PLAN",
        "THUMBNAIL_RESEARCH_READY": "THUMBNAIL_RESEARCH",
        "THUMBNAIL_CONCEPTS_READY": "THUMBNAIL_CONCEPTS",
        "THUMBNAIL_READY": "THUMBNAIL_EVALUATION",
        "SHORTS_READY": "SHORTS_PLAN",
        "QUALITY_AUDIT_PASSED": "QUALITY_AUDIT",
    }

    def evaluate(
        self, artifact: WorkflowArtifact, result: AgentTaskResult, next_state: str
    ) -> GateDecision:
        reasons: list[str] = []
        expected = self.REQUIRED_TYPES.get(next_state)
        if result.status is not AgentTaskStatus.PASS:
            reasons.append(f"agent_status={result.status.value}")
        if expected and artifact.artifact_type != expected:
            reasons.append(f"artifact_type={artifact.artifact_type}; expected={expected}")
        if not artifact.run_id or not artifact.video_id:
            reasons.append("artifact_identity_missing")
        if result.artifact_id != artifact.artifact_id:
            reasons.append("result_artifact_id_mismatch")
        if not 0.0 <= result.confidence <= 1.0:
            reasons.append("confidence_out_of_range")
        if next_state == "SEO_READY":
            self._require_keys(
                artifact.payload, ("title_candidates", "description", "tags"), reasons
            )
            # IMPORTANT: Only accept scores with independent scorer provenance.
            # Scores must come from title_scoring list with an evaluator field,
            # and that evaluator must be different from the generating agent.
            # This prevents agents from self-certifying their own output.
            scores = artifact.payload.get("title_scoring") or []
            if scores:
                independent_scores = []
                for item in scores:
                    if isinstance(item, dict):
                        score_val = float(item.get("score", 0))
                        evaluator = item.get("evaluator") or ""
                        # Accept score only if evaluator is present and different from source_agent
                        if evaluator and evaluator != artifact.source_agent:
                            independent_scores.append(score_val)
                if independent_scores and max(independent_scores) < 85:
                    reasons.append("seo_score_below_85")
                elif not independent_scores and artifact.payload.get("score") is not None:
                    # Self-assigned score without independent evaluator is not acceptable
                    reasons.append("seo_score_not_independent")
            elif artifact.payload.get("score") is not None:
                # Direct "score" field without independent evaluator provenance is not acceptable
                reasons.append("seo_score_not_independent")
            if artifact.payload.get("claims_blocked") is True:
                reasons.append("seo_claims_blocked")
        if next_state == "THUMBNAIL_CONCEPTS_READY":
            concepts = artifact.payload.get("concepts")
            if not isinstance(concepts, list) or len(concepts) < 3:
                reasons.append("thumbnail_concepts_minimum_is_3")
        if next_state == "THUMBNAIL_READY":
            candidates = artifact.payload.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                reasons.append("thumbnail_candidates_missing")
            else:
                for index, candidate in enumerate(candidates):
                    score = candidate.get("score") if isinstance(candidate, dict) else None
                    if score is not None and float(score) < 85:
                        reasons.append(f"thumbnail_{index}_score_below_85")
        if next_state == "QUALITY_AUDIT_PASSED" and artifact.payload.get("passed") is not True:
            reasons.append("quality_audit_not_passed")
        return GateDecision(not reasons, tuple(reasons))

    @staticmethod
    def _require_keys(payload: dict[str, Any], keys: tuple[str, ...], reasons: list[str]) -> None:
        for key in keys:
            if not payload.get(key):
                reasons.append(f"required_field_missing={key}")
