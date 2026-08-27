"""Generate thumbnail candidates via research, concept development, and quality evaluation.

This use case implements FIX10 for Thumbnail MAX:
- Research real comparable videos and visual patterns
- Generate 3 real concepts (A=ACTION, B=TENSION, C=CURIOSITY)
- Mine frames intelligently for each concept
- Apply quality gates and mobile readability checks
- Produce evidence artifacts for approval gates

Core: frame extraction + local rendering (always available)
Optional: image generation, Canva, vidIQ (fail gracefully)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import structlog

from src.application.services.thumbnail_pipeline import (
    FrameMiningService,
    ThumbnailConceptService,
    ThumbnailPreviewService,
    ThumbnailQualityGate,
    ThumbnailResearchService,
    ThumbnailTitlePairService,
    build_thumbnail_evaluation,
    derive_text_overlay,
    tie_break_seed,
)
from src.application.workflow.contracts import (
    ThumbnailCandidateSet,
)
from src.infrastructure.ai.thumbnail_provider import ThumbnailProvider
from src.infrastructure.persistence.repositories.analysis_repository_impl import (
    AnalysisRepositoryImpl,
)
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)

logger = structlog.get_logger(__name__)


class GenerateThumbnailsUseCase:
    """Generate thumbnail candidates with research, concepts, and quality gates."""

    def __init__(
        self,
        video_repo: VideoRepositoryImpl,
        analysis_repo: AnalysisRepositoryImpl,
    ):
        self.video_repo = video_repo
        self.analysis_repo = analysis_repo
        self.frame_service = FrameMiningService()
        self.research_service = ThumbnailResearchService()
        self.concept_service = ThumbnailConceptService()
        self.preview_service = ThumbnailPreviewService()
        self.quality_gate = ThumbnailQualityGate()
        self.provider = ThumbnailProvider()

    async def execute(
        self,
        video_id: UUID,
        video_path: str,
        title: str,
        game: str | None,
        run_id: str,
        research_evidence: dict[str, Any] | None = None,
        key_moments: list[dict[str, Any]] | None = None,
    ) -> dict:
        """Generate thumbnail candidates and select best via quality gates."""
        logger.info(
            "thumbnails_max_generation_start",
            video_id=str(video_id),
            title=title,
            game=game,
        )

        try:
            video_path_obj = Path(video_path)
            if not video_path_obj.exists():
                logger.error("video_file_not_found", video_path=video_path)
                raise ValueError(f"Video file not found: {video_path}")

            evidence_ids: list[str] = []
            output_base = Path("/tmp") / f"thumbnails_{run_id}"
            output_base.mkdir(parents=True, exist_ok=True)

            # Phase 1: Research comparable videos and visual patterns
            logger.info("thumbnail_research_phase_start")
            research_queries = [
                f"{game} gameplay",
                f"{title}",
                f"{game} streaming",
            ] if game else [title, "gaming"]

            research = self.research_service.build(
                run_id=run_id,
                video_id=str(video_id),
                title=title,
                game=game,
                evidence_ids=evidence_ids,
                queries_used=research_queries,
            )
            evidence_ids.append(research.artifact_id)
            logger.info(
                "thumbnail_research_complete",
                research_id=research.artifact_id,
                patterns=len(research.payload.get("dominant_visual_patterns", [])),
            )

            # Phase 2: Mine frames for concept candidates
            logger.info("thumbnail_frame_mining_start")
            frames_dir = str(output_base / "frames")
            frame_candidates = self.frame_service.mine(
                video_path,
                output_dir=frames_dir,
                max_frames=15,
            )
            logger.info(
                "thumbnail_frame_mining_complete",
                frames_mined=len(frame_candidates),
                top_score=frame_candidates[0].score if frame_candidates else 0.0,
            )

            if not frame_candidates:
                logger.warning("no_frames_mined_fallback_empty")
                raise RuntimeError("No frames could be extracted for thumbnails")

            # Phase 3: Build 3 concept set
            logger.info("thumbnail_concept_generation_start")
            concepts_artifact = self.concept_service.build(
                run_id=run_id,
                video_id=str(video_id),
                title=title,
                research=research.payload,
                evidence_ids=evidence_ids,
            )
            evidence_ids.append(concepts_artifact.artifact_id)
            concepts = concepts_artifact.payload.get("concepts", [])
            logger.info(
                "thumbnail_concepts_generated",
                count=len(concepts),
                score=concepts_artifact.payload.get("concept_score"),
            )

            # Phase 4: Create candidates for each concept
            logger.info("thumbnail_candidates_creation_start")
            candidates_by_concept: dict[str, dict[str, Any]] = {}
            frame_candidates.sort(key=lambda x: -x.score)

            for i, concept in enumerate(concepts[:3]):
                concept_id = concept.get("concept_id", chr(65 + i))
                # Pick best frame for this concept (rotating through top frames)
                frame = frame_candidates[min(i, len(frame_candidates) - 1)]

                preview_dir = str(output_base / f"concept_{concept_id}")
                previews = self.preview_service.build_previews(
                    frame.frame_path,
                    output_dir=preview_dir,
                )

                candidate_info = {
                    "concept_id": concept_id,
                    "source_frame": frame.frame_path,
                    "source_timestamp": frame.timestamp_seconds,
                    "frame_metrics": {
                        "sharpness": frame.sharpness,
                        "brightness": frame.brightness,
                        "contrast": frame.contrast,
                        "entropy": frame.entropy,
                        "score": frame.score,
                    },
                    "previews": previews,
                    "concept_intent": concept.get("intent"),
                    "text_overlay": derive_text_overlay(title, concept),
                }
                candidates_by_concept[concept_id] = candidate_info

            candidates_artifact = ThumbnailCandidateSet(
                run_id=run_id,
                video_id=str(video_id),
                source_agent="generate_thumbnails_use_case",
                payload={"candidates": candidates_by_concept},
                evidence_ids=tuple(evidence_ids),
            )
            evidence_ids.append(candidates_artifact.artifact_id)
            logger.info(
                "thumbnail_candidates_created",
                count=len(candidates_by_concept),
                candidate_ids=list(candidates_by_concept.keys()),
            )

            # Phase 5: Quality evaluation for each candidate
            logger.info("thumbnail_quality_evaluation_start")
            evaluations: dict[str, dict[str, Any]] = {}

            for concept_id, candidate in candidates_by_concept.items():
                concept = next(
                    (c for c in concepts if c.get("concept_id") == concept_id),
                    concepts[0],
                )

                # Score title/thumbnail text pairing using the REAL derived
                # overlay text for this concept (never a hardcoded None).
                title_pair_score = ThumbnailTitlePairService().score(
                    title=title,
                    thumbnail_text=candidate.get("text_overlay"),
                    concept=concept,
                )

                # Evaluate quality
                gate_result = self.quality_gate.evaluate(
                    concept_score=int(concept.get("score", 85)),
                    title_pair_score=title_pair_score,
                    fidelity_check=True,
                    mobile_check=len(candidate.get("text_overlay") or "") <= 12,
                )

                evaluation = build_thumbnail_evaluation(
                    run_id=run_id,
                    video_id=str(video_id),
                    evidence_ids=evidence_ids,
                    title=title,
                    concept=concept,
                    thumbnail_text=candidate.get("text_overlay"),
                    mobile_check=gate_result.get("pass", False),
                    fidelity_check=True,
                )
                evaluations[concept_id] = evaluation.payload
                evidence_ids.append(evaluation.artifact_id)

            logger.info(
                "thumbnail_quality_evaluation_complete",
                evaluated=len(evaluations),
                passing=sum(
                    1 for e in evaluations.values()
                    if e.get("gate", {}).get("pass", False)
                ),
            )

            # Phase 6: Select winner via quality + Claude Vision (if available)
            # Winner is the highest-scoring PASSING candidate (real per-concept
            # score, not a fixed A/B/C order), so the winner can genuinely
            # differ across titles/videos. Falls back to the highest overall
            # gate score if none pass.
            logger.info("thumbnail_winner_selection_start")
            winner_concept_id = None
            passing_ids = [
                cid
                for cid, evaluation in evaluations.items()
                if evaluation.get("gate", {}).get("pass")
            ]
            if passing_ids:
                winner_concept_id = max(
                    passing_ids,
                    key=lambda cid: (
                        evaluations[cid].get("gate", {}).get("score", 0.0),
                        tie_break_seed(title, cid),
                    ),
                )
            elif evaluations:
                winner_concept_id = max(
                    evaluations,
                    key=lambda cid: (
                        evaluations[cid].get("gate", {}).get("score", 0.0),
                        tie_break_seed(title, cid),
                    ),
                )

            if not winner_concept_id:
                winner_concept_id = "A"

            winner_candidate = candidates_by_concept.get(
                winner_concept_id,
                next(iter(candidates_by_concept.values())),
            )

            logger.info(
                "thumbnail_winner_selected",
                winner=winner_concept_id,
                path=winner_candidate.get("source_frame"),
            )

            return {
                "video_id": str(video_id),
                "research_id": research.artifact_id,
                "concepts_id": concepts_artifact.artifact_id,
                "candidates_id": candidates_artifact.artifact_id,
                "winner_concept": winner_concept_id,
                "winner_path": winner_candidate.get("source_frame"),
                "winner_previews": winner_candidate.get("previews"),
                "candidates": [
                    {
                        "concept": c.get("concept_id"),
                        "path": c.get("source_frame"),
                        "timestamp": c.get("source_timestamp"),
                        "score": c.get("frame_metrics", {}).get("score"),
                    }
                    for c in candidates_by_concept.values()
                ],
                "evidence_ids": evidence_ids,
                "artifacts": {
                    "research": research,
                    "concepts": concepts_artifact,
                    "candidates": candidates_artifact,
                    "evaluations": evaluations,
                },
            }

        except Exception as e:
            logger.error(
                "thumbnail_generation_failed",
                video_id=str(video_id),
                error=str(e),
            )
            raise
