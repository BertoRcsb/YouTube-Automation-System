from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.application.workflow.contracts import (
    AgentTaskInput,
    AgentTaskResult,
    CompetitorReport,
    ContentStrategy,
    EditPlanArtifact,
    QualityAudit,
    ResearchReport,
    SEOPlan,
    ShortsPlan,
    ThumbnailCandidateSet,
    ThumbnailConceptSet,
    ThumbnailEvaluation,
    ThumbnailResearch,
    VideoMap,
)
from src.domain.enums.agent_task_status import AgentTaskStatus
from src.domain.enums.workflow_state import WorkflowState


@dataclass(slots=True)
class AgentOutput:
    artifact: Any
    result: AgentTaskResult


class VideoForensicsAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], analysis: dict[str, Any] | None = None) -> AgentOutput:
        duration = float(video.get("duration_seconds") or 0.0)
        payload = {
            "video": video,
            "analysis": analysis or {},
            "timeline": [
                {
                    "start_ms": 0,
                    "end_ms": int(min(duration, 30.0) * 1000),
                    "label": "hook",
                    "decision": "KEEP",
                }
            ],
            "top_frame_candidates": analysis.get("top_frame_candidates", []) if analysis else [],
        }
        artifact = VideoMap(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.82,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"duration_seconds": duration},
                recommended_action=WorkflowState.VIDEO_ANALYZED.value,
            ),
        )


class NicheResearchAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], market: str = "GLOBAL") -> AgentOutput:
        queries = [video.get("title", ""), video.get("game", ""), f"{video.get('game', '')} {market}"]
        evidence_ids = list(task.previous_artifact_ids)
        payload = {
            "niche": video.get("game") or "gaming",
            "market": market,
            "queries_used": [q for q in queries if q],
            "vidiq_status": "NOT_CONNECTED",
            "queries": {
                "core": [video.get("game", ""), f"{video.get('game', '')} PS5"],
                "mods": [f"{video.get('game', '')} mods"],
            },
        }
        report = ResearchReport(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(evidence_ids),
        )
        return AgentOutput(
            artifact=report,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.75,
                artifact_type=report.artifact_type,
                artifact_id=report.artifact_id,
                evidence_ids=evidence_ids,
                metrics={"queries_used": len(payload["queries_used"])},
                recommended_action=WorkflowState.RESEARCH_COMPLETE.value,
            ),
        )


class CompetitorIntelligenceAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any]) -> AgentOutput:
        payload = {
            "tier_a_established": [],
            "tier_b_mid": [],
            "tier_c_breakout": [],
            "market": "GLOBAL" if (video.get("game") or "").lower() != "arma reforger" else "BR",
            "visual_patterns": [
                "first-person or strong operator closeup",
                "high-contrast action focus",
                "short text or no text",
            ],
        }
        artifact = CompetitorReport(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.68,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                recommended_action=WorkflowState.RESEARCH_COMPLETE.value,
            ),
        )


class ContentStrategyAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], research: dict[str, Any]) -> AgentOutput:
        payload = {
            "audience": research.get("niche") or video.get("game") or "gaming",
            "content_promise": f"Real gameplay em {video.get('game') or 'gaming'}",
            "primary_emotion": "tension",
            "secondary_emotion": "curiosity",
            "story_angle": "evidence-first gameplay breakdown",
            "search_angle": "PS5 console search intent",
            "community_angle": "what the audience wants to see next",
        }
        artifact = ContentStrategy(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.8,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                recommended_action=WorkflowState.CONTENT_STRATEGY_READY.value,
            ),
        )


class StoryEditAgent:
    def run(self, task: AgentTaskInput, *, video_map: dict[str, Any], strategy: dict[str, Any]) -> AgentOutput:
        duration = float(video_map.get("video", {}).get("duration_seconds") or 0.0)
        payload = {
            "cuts": [
                {"start": "00:00:00", "end": "00:00:15", "reason": "hook"},
            ],
            "keeps": [
                {"start": "00:00:15", "end": f"00:{int(duration // 60):02d}:{int(duration % 60):02d}", "reason": "context"},
            ],
            "strategy": strategy,
        }
        artifact = EditPlanArtifact(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.77,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                recommended_action=WorkflowState.EDIT_PLAN_READY.value,
            ),
        )


class SEOArchitectAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], strategy: dict[str, Any]) -> AgentOutput:
        base_title = video.get("title") or "YouTube Video"
        title_candidates = [
            base_title,
            f"{video.get('game') or 'Gaming'} no PS5: real gameplay",
            f"{video.get('game') or 'Gaming'} em ação real no PS5",
        ]
        payload = {
            "title_candidates": title_candidates,
            "description": strategy.get("content_promise") or base_title,
            "keywords": [video.get("game"), "PS5", "gameplay"],
            "tags": [video.get("game"), "PS5", "gameplay"],
            "hashtags": ["#PS5", "#Gameplay"],
            "search_intent": "DISCOVERY",
            "score": 85,
            "chapters": [],
            "cards": [],
            "end_screen": [],
            "comment_pinned": "",
        }
        artifact = SEOPlan(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.8,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"score": payload["score"]},
                recommended_action=WorkflowState.SEO_READY.value,
            ),
        )


class ThumbnailResearchAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], research: dict[str, Any]) -> AgentOutput:
        payload = {
            "queries_used": research.get("queries_used", []),
            "dominant_visual_patterns": [
                "operator closeup",
                "action in background",
                "short text",
            ],
            "saturated_patterns": ["generic soldier + explosion"],
            "emerging_patterns": ["real frame-first", "strong subject isolation"],
            "reference_count": 30,
        }
        artifact = ThumbnailResearch(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.7,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                recommended_action=WorkflowState.THUMBNAIL_RESEARCH_READY.value,
            ),
        )


class ThumbnailConceptAgent:
    def run(self, task: AgentTaskInput, *, video: dict[str, Any], research: dict[str, Any]) -> AgentOutput:
        concepts = [
            {
                "concept_id": "A",
                "intent": "tension",
                "primary_emotion": "tension",
                "visual_story": "Close operator under fire with strong subject isolation",
                "text_strategy": "0-3 words",
                "expected_click_reason": "clear conflict",
            },
            {
                "concept_id": "B",
                "intent": "scale",
                "primary_emotion": "spectacle",
                "visual_story": "Vehicle or helicopter context with battlefield scale",
                "text_strategy": "short label",
                "expected_click_reason": "big scene",
            },
            {
                "concept_id": "C",
                "intent": "curiosity",
                "primary_emotion": "surprise",
                "visual_story": "Unexpected but faithful frame from the video",
                "text_strategy": "minimal text",
                "expected_click_reason": "oddity",
            },
        ]
        artifact = ThumbnailConceptSet(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload={"concepts": concepts, "winner": concepts[0], "concept_score": 88},
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.76,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"concept_score": 88},
                recommended_action=WorkflowState.THUMBNAIL_CONCEPTS_READY.value,
            ),
        )


class ThumbnailCandidateAgent:
    def run(self, task: AgentTaskInput, *, concepts: dict[str, Any]) -> AgentOutput:
        payload = {
            "candidates": [
                {
                    "candidate_id": "WINNER",
                    "score": 90,
                    "reason": "best evidence fit",
                }
            ],
            "title_thumbnail_pairing": {
                "title": concepts.get("title") or "context title",
                "thumbnail": concepts.get("winner"),
            },
        }
        artifact = ThumbnailCandidateSet(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.8,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"score": 90},
                recommended_action=WorkflowState.THUMBNAIL_READY.value,
            ),
        )


class ThumbnailEvaluationAgent:
    def run(self, task: AgentTaskInput, *, candidate: dict[str, Any], title: str) -> AgentOutput:
        payload = {
            "score": 91,
            "fidelity": True,
            "mobile_readability": True,
            "title_pairing": title,
            "candidate": candidate,
        }
        artifact = ThumbnailEvaluation(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.84,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"score": 91},
                recommended_action=WorkflowState.THUMBNAIL_READY.value,
            ),
        )


class ShortsAgent:
    def run(self, task: AgentTaskInput, *, edit_plan: dict[str, Any]) -> AgentOutput:
        payload = {
            "candidates": [
                {"hook": "interesting moment", "event": "action", "payoff": "next beat"},
            ],
            "source": edit_plan,
        }
        artifact = ShortsPlan(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.7,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                recommended_action=WorkflowState.SHORTS_READY.value,
            ),
        )


class QualityAuditor:
    def run(self, task: AgentTaskInput, *, artifacts: list[dict[str, Any]]) -> AgentOutput:
        payload = {
            "checks": [
                "state_valid",
                "thumbnail_mobile_ready",
                "approval_gate_present",
            ],
            "passed": True,
            "artifacts": artifacts,
        }
        artifact = QualityAudit(
            run_id=task.run_id,
            video_id=task.video_id,
            source_agent=task.agent_name,
            payload=payload,
            evidence_ids=tuple(task.previous_artifact_ids),
        )
        return AgentOutput(
            artifact=artifact,
            result=AgentTaskResult(
                status=AgentTaskStatus.PASS,
                confidence=0.9,
                artifact_type=artifact.artifact_type,
                artifact_id=artifact.artifact_id,
                evidence_ids=list(task.previous_artifact_ids),
                metrics={"passed": True},
                recommended_action=WorkflowState.QUALITY_AUDIT_PASSED.value,
            ),
        )

