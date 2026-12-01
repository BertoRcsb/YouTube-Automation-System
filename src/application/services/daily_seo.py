"""Evidence-grounded metadata for locally prepared gaming media."""

from __future__ import annotations

import re
from typing import Any

from src.application.services.daily_research import (
    YOUTUBE_DESCRIPTION_LIMIT,
    YOUTUBE_TAGS_LIMIT,
    YOUTUBE_TITLE_LIMIT,
    _clean_text,
    _tag_cost,
    _utf8_limit,
    _vidiq_terms,
)


def build_media_metadata(
    *, game: str, moment: dict[str, Any], research: dict[str, Any], kind: str
) -> tuple[str, str, list[str]]:
    """Describe the supplied moment without inferring events from market research.

    Transcript snippets are presented as speech, not as proof of an in-game
    event. An empty result keeps unsupported candidates out of publication.
    """
    game = _clean_text(game)
    summary = _clean_text(moment.get("factual_summary"))
    rows = moment.get("transcript_evidence") or []
    quotes = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                quote = _clean_text(row.get("text"))
                if quote and quote.casefold() not in {q.casefold() for q in quotes}:
                    quotes.append(quote)
    if not game or not (summary or quotes):
        return "", "", []

    format_name = {
        "shorts": "Short",
        "short": "Short",
        "cuts": "Corte",
        "cut": "Corte",
        "gameplay": "Gameplay",
    }.get(kind.casefold(), "Vídeo")
    # An observed summary is a stronger title than spoken words, which may
    # contain speculation or describe something outside the recorded scene.
    title = (
        f"{game} | {summary}" if summary else f"{game} | {format_name}: conversa durante a partida"
    )
    title = _utf8_limit(title, YOUTUBE_TITLE_LIMIT)
    intro = f"{format_name} de {game} no Berto RCSB Plays | J4CKASS."
    parts = [intro]
    cta = "Qual foi sua impressão deste trecho? Deixe seu comentário e inscreva-se para acompanhar mais vídeos do canal."
    body_limit = YOUTUBE_DESCRIPTION_LIMIT - len(("\n\n" + cta).encode("utf-8"))
    if summary:
        parts.append("Neste trecho: " + _utf8_limit(summary, 1000))
    # Include only complete, distinct excerpts and reserve room for the CTA.
    for quote in quotes:
        paragraph = f"Fala registrada no trecho: “{quote}”"
        if len("\n\n".join([*parts, paragraph]).encode("utf-8")) <= body_limit:
            parts.append(paragraph)
    description = "\n\n".join([*parts, cta])

    evidence = " ".join([game, summary, *quotes]).casefold()
    evidence_tokens = set(re.findall(r"[\w]+", evidence))
    candidates = [game, f"{game} gameplay"]
    entries = research.get("keywords") or []
    if isinstance(entries, list):
        candidates.extend(row.get("keyword", "") for row in entries if isinstance(row, dict))
    vidiq = research.get("vidiq")
    if isinstance(vidiq, dict) and vidiq.get("used") is True:
        candidates.extend(term for term, _ in _vidiq_terms(research))
    tags: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        tag = _clean_text(candidate)
        tokens = set(re.findall(r"[\w]+", tag.casefold()))
        if candidate == f"{game} gameplay":
            tokens.discard("gameplay")
        if not tag or not tokens or not tokens.issubset(evidence_tokens):
            continue
        tag = _utf8_limit(tag, 100)
        if tag.casefold() not in seen and _tag_cost([*tags, tag]) <= YOUTUBE_TAGS_LIMIT:
            tags.append(tag)
            seen.add(tag.casefold())
    return title, description, tags
