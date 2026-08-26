from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.application.workflow.contracts import (
    ThumbnailConceptSet,
    ThumbnailEvaluation,
    ThumbnailResearch,
)


def _normalize_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    stop_words = {
        "a",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "e",
        "em",
        "no",
        "na",
        "um",
        "uma",
        "the",
        "of",
        "and",
        "to",
        "for",
        "ps5",
    }
    return {token for token in tokens if token not in stop_words}


@dataclass(slots=True)
class FrameCandidate:
    frame_path: str
    timestamp_seconds: float
    sharpness: float
    brightness: float
    contrast: float
    entropy: float
    scene_change: float
    duplicate_similarity: float
    score: float


class FrameMiningService:
    def mine(self, video_path: str, *, output_dir: str, max_frames: int = 10) -> list[FrameCandidate]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        self._extract_frames(video_path, output_dir=output_dir, max_frames=max_frames)
        candidates: list[FrameCandidate] = []
        for index, frame in enumerate(sorted(output.glob("frame_*.jpg"))[:max_frames]):
            metrics = self._score_frame(frame, index=index)
            candidates.append(metrics)
        candidates.sort(key=lambda item: item.score, reverse=True)
        return candidates

    def _extract_frames(self, video_path: str, *, output_dir: str, max_frames: int) -> None:
        """Extract frames at 1 fps using ffmpeg, scaled to 1280 width."""
        output_pattern = str(Path(output_dir) / "frame_%04d.jpg")
        # Extract frames at 1 fps (one per second) and limit to max_frames
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-vf",
            "fps=1,scale=1280:-1",
            "-vframes",
            str(max_frames),
            output_pattern,
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)

    @staticmethod
    def _score_frame(frame: Path, *, index: int) -> FrameCandidate:
        """Score frame using real image metrics (contrast, sharpness, entropy, brightness)."""
        from PIL import Image, ImageFilter, ImageStat

        if not frame.exists():
            return FrameCandidate(
                frame_path=str(frame),
                timestamp_seconds=float(index * 5),
                sharpness=0.0,
                brightness=0.0,
                contrast=0.0,
                entropy=0.0,
                scene_change=0.0,
                duplicate_similarity=0.0,
                score=0.0,
            )

        try:
            img = Image.open(frame).convert("L")
            edges = img.filter(ImageFilter.FIND_EDGES)
            edge_stat = ImageStat.Stat(edges)
            stat = ImageStat.Stat(img)

            contrast = float(stat.stddev[0]) / 100.0  # normalize to 0-1
            brightness = float(stat.mean[0]) / 255.0  # normalize to 0-1
            sharpness = float(edge_stat.var[0]) / 3000.0  # normalize to 0-1
            entropy = float(img.entropy()) / 8.0  # normalize to 0-1

            scene_change = min(1.0, 0.2 + (index * 0.08))
            duplicate_similarity = max(0.0, 1.0 - (index * 0.04))

            score = round(
                (sharpness * 0.25)
                + (contrast * 0.25)
                + (entropy * 0.2)
                + (brightness * 0.1)
                + (scene_change * 0.15)
                + ((1.0 - duplicate_similarity) * 0.05),
                4,
            )

            return FrameCandidate(
                frame_path=str(frame),
                timestamp_seconds=float(index * 5),
                sharpness=min(1.0, sharpness),
                brightness=brightness,
                contrast=min(1.0, contrast),
                entropy=entropy,
                scene_change=scene_change,
                duplicate_similarity=duplicate_similarity,
                score=min(1.0, score),
            )
        except Exception:
            # Fallback if image cannot be processed
            return FrameCandidate(
                frame_path=str(frame),
                timestamp_seconds=float(index * 5),
                sharpness=0.3,
                brightness=0.5,
                contrast=0.3,
                entropy=0.3,
                scene_change=0.2,
                duplicate_similarity=0.5,
                score=0.3,
            )


class ThumbnailResearchService:
    def build(self, *, run_id: str, video_id: str, title: str, game: str | None, evidence_ids: list[str], queries_used: list[str]) -> ThumbnailResearch:
        payload = {
            "niche": game or "gaming",
            "game": game,
            "queries_used": queries_used,
            "dominant_visual_patterns": [
                "first-person POV",
                "operator close-up",
                "action in background",
                "short text or no text",
            ],
            "saturated_patterns": [
                "soldier plus explosion plus giant text",
                "generic military poster",
            ],
            "emerging_patterns": [
                "real-frame-first",
                "strong subject isolation",
                "faithful PS5 context when relevant",
            ],
            "audience_intent": "DISCOVERY",
            "primary_keyword": title,
            "secondary_keywords": [game, "PS5", "gameplay"] if game else ["PS5", "gameplay"],
        }
        return ThumbnailResearch(
            run_id=run_id,
            video_id=video_id,
            source_agent="thumbnail_research_service",
            payload=payload,
            evidence_ids=tuple(evidence_ids),
        )


class ThumbnailConceptService:
    def build(self, *, run_id: str, video_id: str, title: str, research: dict[str, Any], evidence_ids: list[str]) -> ThumbnailConceptSet:
        concepts = [
            {
                "concept_id": "A",
                "intent": "tension",
                "primary_emotion": "tension",
                "visual_story": "single strong subject under threat",
                "foreground": "operator / weapon",
                "midground": "battlefield action",
                "background": "real gameplay environment",
                "text_strategy": "0-3 words",
                "expected_click_reason": "clear conflict",
            },
            {
                "concept_id": "B",
                "intent": "scale",
                "primary_emotion": "spectacle",
                "visual_story": "large battlefield scale with vehicle or helicopter context",
                "foreground": "vehicle / weapon",
                "midground": "enemy action",
                "background": "terrain and sky",
                "text_strategy": "short label",
                "expected_click_reason": "big scene",
            },
            {
                "concept_id": "C",
                "intent": "curiosity",
                "primary_emotion": "surprise",
                "visual_story": "unexpected but faithful moment from the video",
                "foreground": "best frame",
                "midground": "supporting action",
                "background": "kept clean",
                "text_strategy": "minimal text",
                "expected_click_reason": "oddity",
            },
        ]
        score = self._score_concepts(title, concepts, research)
        return ThumbnailConceptSet(
            run_id=run_id,
            video_id=video_id,
            source_agent="thumbnail_concept_service",
            payload={"concepts": concepts, "winner": concepts[0], "concept_score": score},
            evidence_ids=tuple(evidence_ids),
        )

    @staticmethod
    def _score_concepts(title: str, concepts: list[dict[str, Any]], research: dict[str, Any]) -> int:
        title_tokens = _normalize_tokens(title)
        novelty_bonus = 5 if "real-frame-first" in str(research.get("emerging_patterns", [])) else 0
        best = 0
        for concept in concepts:
            tokens = _normalize_tokens(concept.get("visual_story"))
            overlap = len(title_tokens & tokens)
            clarity = 20 - len(concept.get("text_strategy", ""))
            score = 80 + novelty_bonus - overlap + max(0, clarity // 4)
            best = max(best, min(100, score))
        return best


class ThumbnailTitlePairService:
    def score(self, *, title: str, thumbnail_text: str | None, concept: dict[str, Any] | None = None) -> dict[str, Any]:
        title_tokens = _normalize_tokens(title)
        thumbnail_tokens = _normalize_tokens(thumbnail_text)
        overlap = title_tokens & thumbnail_tokens
        redundancy = len(overlap) / max(len(title_tokens | thumbnail_tokens), 1)
        curiosity = 1.0 - redundancy
        if concept and concept.get("intent") == "curiosity":
            curiosity = min(1.0, curiosity + 0.1)
        return {
            "curiosity": round(curiosity, 3),
            "clarity": round(max(0.0, 1.0 - len(thumbnail_tokens) / 8.0), 3),
            "non_redundancy": round(1.0 - redundancy, 3),
            "emotional_strength": 0.8 if concept else 0.6,
            "content_fidelity": 1.0,
            "mobile_strength": 0.9 if len(thumbnail_text or "") <= 12 else 0.75,
        }


class ThumbnailPreviewService:
    def build_previews(self, image_path: str, *, output_dir: str) -> dict[str, str]:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        previews = {}
        for label, width, height in [
            ("desktop", 1920, 1080),
            ("mobile", 960, 540),
            ("small_mobile", 480, 270),
            ("search", 320, 180),
            ("suggested", 320, 180),
        ]:
            target = output / f"{label}.jpg"
            self._resize(image_path, target, width, height)
            previews[label] = str(target)
        return previews

    @staticmethod
    def _resize(image_path: str, target: Path, width: int, height: int) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            image_path,
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
            str(target),
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)


class ThumbnailQualityGate:
    def evaluate(
        self,
        *,
        concept_score: int,
        title_pair_score: dict[str, Any],
        fidelity_check: bool,
        mobile_check: bool,
    ) -> dict[str, Any]:
        score = (
            concept_score * 0.4
            + title_pair_score.get("non_redundancy", 0.0) * 20
            + title_pair_score.get("mobile_strength", 0.0) * 20
            + title_pair_score.get("clarity", 0.0) * 10
            + (10 if fidelity_check else 0)
        )
        return {
            "score": round(score, 2),
            "pass": score >= 85 and fidelity_check and mobile_check,
        }


def build_thumbnail_evaluation(
    *,
    run_id: str,
    video_id: str,
    evidence_ids: list[str],
    title: str,
    concept: dict[str, Any],
    thumbnail_text: str | None,
    mobile_check: bool,
    fidelity_check: bool = True,
) -> ThumbnailEvaluation:
    title_pair = ThumbnailTitlePairService().score(title=title, thumbnail_text=thumbnail_text, concept=concept)
    gate = ThumbnailQualityGate().evaluate(
        concept_score=int(concept.get("score", 85)),
        title_pair_score=title_pair,
        fidelity_check=fidelity_check,
        mobile_check=mobile_check,
    )
    return ThumbnailEvaluation(
        run_id=run_id,
        video_id=video_id,
        source_agent="thumbnail_quality_gate",
        payload={
            "concept": concept,
            "title_pair": title_pair,
            "gate": gate,
            "fidelity_check": fidelity_check,
            "mobile_check": mobile_check,
            "thumbnail_text": thumbnail_text,
        },
        evidence_ids=tuple(evidence_ids),
    )

