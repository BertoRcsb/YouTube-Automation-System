"""Evidence-grounded metadata for locally prepared gaming media."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Any

from src.application.services import natural_text
from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_research import (
    YOUTUBE_DESCRIPTION_LIMIT,
    YOUTUBE_TAGS_LIMIT,
    YOUTUBE_TITLE_LIMIT,
    _clean_text,
    _tag_cost,
    _utf8_limit,
    _vidiq_terms,
)


def _profile(game: str) -> dict[str, Any]:
    from src.application.services.series_templates import SeriesTemplates

    try:
        return SeriesTemplates.load().match(game) or {}
    except (OSError, ValueError):
        return {}


def bank_phrase(
    *, event: str | None, key: str, kind: str, recent: Iterable[str] = ()
) -> str:
    """Pick a hand-written phrase from `natural_text.HUMAN_BANK` for the event.

    The start index comes from `key` (a stable id of the segment), so the same
    segment always gets the same phrase. Phrases that repeat a recent opening are
    skipped when possible. Unknown events draw from every event's bank.
    """
    pool = natural_text.HUMAN_BANK.get(str(event or "").upper()) or tuple(
        phrase for phrases in natural_text.HUMAN_BANK.values() for phrase in phrases
    )
    start = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % len(pool)
    order = [pool[(start + offset) % len(pool)] for offset in range(len(pool))]
    recent_list = [item for item in recent if isinstance(item, str)]
    for avoid in (recent_list, []):
        for phrase in order:
            if not natural_text.check_natural(phrase, kind, recent=avoid):
                return phrase
    return order[0]


def build_media_metadata(
    *,
    game: str,
    moment: dict[str, Any],
    research: dict[str, Any],
    kind: str,
    naturalize: bool = False,
    event: str | None = None,
    moment_key: str = "",
    recent: Iterable[str] = (),
) -> tuple[str, str, list[str]]:
    """Describe the supplied moment without inferring events from market research.

    Transcript snippets are presented as speech, not as proof of an in-game
    event. An empty result keeps unsupported candidates out of publication.

    With `naturalize=True` (automatic Shorts only), an observed summary that fails
    `natural_text.check_natural` (event label such as "Explosão observada no jogo")
    is replaced in the TITLE by a human phrase from the event's bank. The description
    keeps the factual summary. The owner's hook never comes with `naturalize`, so it
    is neither changed nor checked.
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
    hook = summary or f"“{quotes[0]}”"
    if naturalize and format_name == "Short" and summary:
        recent_list = [item for item in recent if isinstance(item, str)]
        if natural_text.check_natural(summary, "titulo_short", recent=recent_list):
            hook = bank_phrase(
                event=event,
                key=moment_key or f"{game}|{summary}",
                kind="titulo_short",
                recent=recent_list,
            )
    profile = _profile(game)
    title_tags = [
        str(tag).lower()
        for tag in profile.get("shorts_title_hashtags") or []
        if isinstance(tag, str) and tag.startswith("#")
    ]
    if format_name == "Short" and title_tags:
        # Spec 006: niche Shorts carry the game as hashtags; the game's own one never drops.
        title = _utf8_limit(hook, YOUTUBE_TITLE_LIMIT - len(f" {title_tags[0]}".encode()))
        for tag in title_tags:
            if len(f"{title} {tag}".encode("utf-8")) <= YOUTUBE_TITLE_LIMIT:
                title = f"{title} {tag}"
    else:
        # Spec 006: hook first, game last, as the niche leaders do.
        title = _utf8_limit(f"{hook} | {game}", YOUTUBE_TITLE_LIMIT)
    intro = f"{format_name} de {game} no {load_channel_profile().signature}."
    parts = [summary or f"“{quotes[0]}”", intro]
    cta = "Qual foi sua impressão deste trecho? Deixe seu comentário e inscreva-se para acompanhar mais vídeos do canal."
    body_limit = YOUTUBE_DESCRIPTION_LIMIT - len(("\n\n" + cta).encode("utf-8"))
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
    # Spec 006 (owner order 2026-12-05): the fixed niche list is measured on the
    # market, so it enters without the evidence filter, while the budget allows.
    for raw in profile.get("tags_market") or []:
        tag = _utf8_limit(_clean_text(raw), 100)
        if tag and tag.casefold() not in seen and _tag_cost([*tags, tag]) <= YOUTUBE_TAGS_LIMIT:
            tags.append(tag)
            seen.add(tag.casefold())
    return title, description, tags
