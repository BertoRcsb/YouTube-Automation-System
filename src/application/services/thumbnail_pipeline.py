from __future__ import annotations

import re
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.application.workflow.contracts import (
    ThumbnailConceptSet,
    ThumbnailEvaluation,
    ThumbnailResearch,
)


def tie_break_seed(title: str, concept_id: str) -> int:
    """Deterministic, title-dependent (never concept-identity-fixed) tiebreak.

    Used only when two concepts have an EXACT score tie (e.g. a title that
    shares zero theme keywords with any concept, so the content signal is
    genuinely neutral for all three). Python's ``max()`` otherwise always
    picks the first element in insertion order on ties, which would make
    "A" the silent default winner for every neutral title -- a milder
    echo of the same concept-identity anti-pattern this fix removes. This
    seed varies with the title text, so neutral titles do not all
    collapse onto the same letter either, while staying fully
    deterministic/reproducible for a given (title, concept_id) pair.
    """
    return zlib.crc32(f"{title}|{concept_id}".encode())


_STOP_WORDS = {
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


def _normalize_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {token for token in tokens if token not in _STOP_WORDS}


def derive_text_overlay(title: str, concept: dict[str, Any]) -> str:
    """Derive a short, title-driven thumbnail hook.

    IMPORTANT: overlay word count is derived from the REAL title length
    using the SAME formula for every concept (A/B/C). It must never be a
    fixed per-concept constant (e.g. "concept C always gets 1 word") --
    that previously made ``mobile_strength``/``clarity`` in the quality
    gate structurally favor whichever concept happened to own the
    shortest hardcoded word count, regardless of title content, which
    made the winner deterministically constant across every title (the
    confirmed "always C" regression).

    Concepts may still differ in *which* slice of the title they
    emphasize (a legitimate creative variation for real thumbnails), but
    never in overlay *length*, so structural length-based gate terms stay
    roughly equal across concepts and the content-driven concept score
    can actually decide the winner.
    """
    if not title:
        return ""
    ordered_tokens = re.findall(r"[^\s:._\-|]+", title)
    significant = [t for t in ordered_tokens if t.lower() not in _STOP_WORDS] or ordered_tokens
    if not significant:
        return ""

    # Same word-count formula for every concept: scales mildly with title
    # length, bounded to a realistic thumbnail-hook size (2-4 words).
    word_count = max(2, min(4, (len(significant) + 1) // 2))
    word_count = min(word_count, len(significant))

    concept_id = (concept.get("concept_id") or "").upper()
    if concept_id == "B" and len(significant) > word_count:
        # Emphasize the middle of the title.
        offset = max(0, len(significant) - word_count) // 2
        chosen = significant[offset : offset + word_count]
    elif concept_id == "C" and len(significant) > word_count:
        # Emphasize the payoff/tail of the title.
        chosen = significant[-word_count:]
    else:
        # Emphasize the lead of the title.
        chosen = significant[:word_count]

    return " ".join(chosen).upper()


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
                timestamp_seconds=float(index),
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
                timestamp_seconds=float(index),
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
                timestamp_seconds=float(index),
                sharpness=0.3,
                brightness=0.5,
                contrast=0.3,
                entropy=0.3,
                scene_change=0.2,
                duplicate_similarity=0.5,
                score=0.3,
            )


class ThumbnailResearchService:
    """Builds a thumbnail-research artifact.

    NOTE: this service makes ZERO HTTP/vidIQ calls. The pattern lists below
    are curated local heuristics (a static knowledge base), not live
    competitive research. The payload is marked with
    ``status="SYNTHESIZED_LOCAL"`` / ``data_source="PATTERN_BASED_NO_WEB"``
    so downstream consumers and human reviewers never mistake this for real
    web/vidIQ research (mirrors how VIDIQ_AUTH_REQUIRED and similar markers
    are used elsewhere in this codebase to flag non-real data honestly).

    A real vidIQ "similar_thumbnails" capability exists
    (``VidIQVideoUnderstandingProvider``), but it requires an already
    published ``video_id`` and credit-guarded MCP calls, which is not
    available at this pre-publish thumbnail-generation stage. Routing
    through it is left as a follow-up; honest status marking is the
    minimum fix for now.
    """

    def build(self, *, run_id: str, video_id: str, title: str, game: str | None, evidence_ids: list[str], queries_used: list[str]) -> ThumbnailResearch:
        payload = {
            "status": "SYNTHESIZED_LOCAL",
            "data_source": "PATTERN_BASED_NO_WEB",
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
        concepts: list[dict[str, Any]] = [
            {
                "concept_id": "A",
                "intent": "action_impact",
                "primary_emotion": "impact",
                "visual_story": "single strong subject under threat",
                "foreground": "operator / weapon",
                "midground": "battlefield action",
                "background": "real gameplay environment",
                "text_strategy": "0-3 words",
                "expected_click_reason": "clear conflict",
            },
            {
                "concept_id": "B",
                "intent": "tension_curiosity",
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
                "intent": "payoff_objective",
                "primary_emotion": "surprise",
                "visual_story": "unexpected but faithful moment from the video",
                "foreground": "best frame",
                "midground": "supporting action",
                "background": "kept clean",
                "text_strategy": "minimal text",
                "expected_click_reason": "oddity",
            },
        ]
        scores = self._score_concepts(title, concepts, research)
        for concept in concepts:
            concept["score"] = scores[concept["concept_id"]]
        winner = max(
            concepts,
            key=lambda c: (c["score"], tie_break_seed(title, c["concept_id"])),
        )
        return ThumbnailConceptSet(
            run_id=run_id,
            video_id=video_id,
            source_agent="thumbnail_concept_service",
            payload={"concepts": concepts, "winner": winner, "concept_score": winner["score"]},
            evidence_ids=tuple(evidence_ids),
        )

    _THEME_FIELDS = (
        "visual_story",
        "foreground",
        "midground",
        "background",
        "primary_emotion",
        "expected_click_reason",
    )

    @classmethod
    def _score_concepts(cls, title: str, concepts: list[dict[str, Any]], research: dict[str, Any]) -> dict[str, int]:
        """Compute a REAL per-concept score driven by title/content fit.

        This is intentionally the DOMINANT, widest-range signal in the
        pipeline: each concept-title token overlap adds a large, visible
        increment, so the score genuinely reflects how well a concept's
        own theme (visual story, subjects, emotion, click reason) matches
        THIS title -- rather than a concept-identity-fixed constant (e.g.
        deriving a bonus from ``len(text_strategy)``, which is the same
        for every title and previously masked the real signal). Different
        titles/concepts must not collapse to the same value or range.
        """
        title_tokens = _normalize_tokens(title)
        novelty_bonus = 5 if "real-frame-first" in str(research.get("emerging_patterns", [])) else 0
        scores: dict[str, int] = {}
        for concept in concepts:
            theme_text = " ".join(str(concept.get(field, "")) for field in cls._THEME_FIELDS)
            theme_tokens = _normalize_tokens(theme_text)
            overlap = len(title_tokens & theme_tokens)
            score = 55 + novelty_bonus + (overlap * 9)
            scores[concept["concept_id"]] = max(0, min(100, score))
        return scores


class ThumbnailTitlePairService:
    def score(self, *, title: str, thumbnail_text: str | None, concept: dict[str, Any] | None = None) -> dict[str, Any]:
        title_tokens = _normalize_tokens(title)
        thumbnail_tokens = _normalize_tokens(thumbnail_text)
        overlap = title_tokens & thumbnail_tokens
        redundancy = len(overlap) / max(len(title_tokens | thumbnail_tokens), 1)
        curiosity = 1.0 - redundancy
        if concept and "curiosity" in (concept.get("intent") or ""):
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
