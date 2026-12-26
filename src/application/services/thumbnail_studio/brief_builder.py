from __future__ import annotations

import re
from typing import TYPE_CHECKING

import structlog

from src.application.services.thumbnail_pipeline import ThumbnailTitlePairService
from src.application.services.thumbnail_studio.models import CandidateSpec, HeroSpec

if TYPE_CHECKING:
    from src.application.services.thumbnail_studio.models import StudioRequest

logger = structlog.get_logger(__name__)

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

_INTENT_BY_CONCEPT = {
    "A": "ACTION/IMPACT",
    "B": "TENSION/CURIOSITY",
    "C": "PAYOFF/OBJECTIVE",
}
_EMOTION_BY_CONCEPT = {
    "A": "impact",
    "B": "tension",
    "C": "surprise",
}


def _significant_words(title: str) -> list[str]:
    tokens = re.findall(r"[^\s:._\-|]+", title or "")
    return [t for t in tokens if t.lower() not in _STOP_WORDS] or tokens


def _candidate_word_slices(words: list[str]) -> list[list[str]]:
    if not words:
        return [[]]
    out: list[list[str]] = []
    n = len(words)
    for count in (1, 2, 3):
        count = min(count, n)
        out.append(words[:count])
        if n > count:
            out.append(words[-count:])
        if n > count * 2:
            offset = (n - count) // 2
            out.append(words[offset : offset + count])
    # de-duplicate, preserving order
    seen: set[tuple[str, ...]] = set()
    unique: list[list[str]] = []
    for w in out:
        key = tuple(w)
        if key not in seen:
            seen.add(key)
            unique.append(w)
    return unique


class BriefBuilder:
    def __init__(self, title_pair_service: ThumbnailTitlePairService | None = None):
        self._pair = title_pair_service or ThumbnailTitlePairService()

    def build(self, request: StudioRequest) -> list[CandidateSpec]:
        concepts = list(request.concepts or [])
        by_id = {str(c.get("concept_id", "")).upper(): c for c in concepts}
        series = request.series_template or {}
        thumb_series = series.get("thumbnail") if isinstance(series, dict) else None
        thumb_series = thumb_series or {}

        specs: list[CandidateSpec] = []
        for concept_id in ("A", "B", "C"):
            concept = by_id.get(concept_id, {"concept_id": concept_id})
            words = self._pick_overlay_words(request.title, concept)
            accent_index = 1 if len(words) >= 2 else None

            hero_subject = thumb_series.get("hero_seed") or self._default_subject(request)
            configured_negative = thumb_series.get("hero_negative")
            negative = (
                configured_negative
                if isinstance(configured_negative, str) and configured_negative
                else HeroSpec(subject=hero_subject).negative
            )
            grading = thumb_series.get("grading") or "teal_orange"
            hero = HeroSpec(
                subject=hero_subject,
                fx=list(thumb_series.get("fx") or ["fire", "sparks"]),
                grading=grading,
                negative=negative,
            )

            header = None
            if thumb_series.get("header"):
                header = dict(thumb_series["header"])

            badge = None
            if thumb_series.get("badge"):
                badge = thumb_series["badge"]
                height = (request.source_probe or {}).get("height", 0)
                if height and height >= 2160:
                    badge = "4k_ps5"

            specs.append(
                CandidateSpec(
                    concept_id=concept_id,
                    intent=_INTENT_BY_CONCEPT[concept_id],
                    emotion=str(concept.get("primary_emotion") or _EMOTION_BY_CONCEPT[concept_id]),
                    overlay_words=words,
                    accent_word_index=accent_index,
                    hero=hero,
                    layout="top",
                    header=header,
                    badge=badge,
                    marker=False,
                )
            )
        return specs

    def _default_subject(self, request: StudioRequest) -> str:
        game = request.game or ""
        return f"military operator, helmet, goggles, face mask, {game}".strip(", ")

    def _pick_overlay_words(self, title: str, concept: dict) -> list[str]:
        words = _significant_words(title)
        candidates = _candidate_word_slices(words)
        if not candidates:
            return []

        best: list[str] | None = None
        best_score = -1.0
        for candidate in candidates:
            try:
                result = self._pair.score(
                    title=title, thumbnail_text=" ".join(candidate).upper(), concept=concept
                )
                score = sum(v for v in result.values() if isinstance(v, (int, float)))
            except Exception:
                score = 0.0
            if (
                best is None
                or score > best_score + 5
                or abs(score - best_score) <= 5
                and len(" ".join(candidate)) < len(" ".join(best))
            ):
                best, best_score = candidate, score
        return [w.upper() for w in (best or candidates[0])][:3]
