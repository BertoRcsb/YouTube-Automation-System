"""Generate Shorts metadata that satisfies every live_shorts_pipeline gate.

The pipeline only validates metadata; until now a human hand-authored it and had
to satisfy roughly fifteen interlocking rules. This module derives it from the
candidate and the research snapshot instead. Output is deterministic, because
the upload bridge compares the remote readback against these exact strings.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from src.application.services.channel_links import ensure_links_block

TAG_LIST_MAX_CHARS = 500
DEFAULT_MAX_HASHTAGS = 12
TITLE_MAX_CHARS = 70  # channel convention (2026-11-09); YouTube's hard cap is 100
CTA_MAX_CHARS = 48

_TITLE_HASHTAGS = ("#shorts",)

def _series_entry(game: str | None) -> Mapping[str, Any]:
    """Resolve a per-media game profile, with only configured defaults."""
    from src.application.services.series_templates import SeriesTemplates

    templates = SeriesTemplates.load()
    return templates.match(game) or dict(templates.defaults)


def _title_prefix_for(entry: Mapping[str, Any]) -> str:
    prefix = str(entry.get("shorts_title_prefix", "")).strip()
    if prefix:
        return prefix if prefix.endswith(" ") else f"{prefix} "
    display_name = str(entry.get("display_name", "")).strip()
    if display_name:
        return f"{display_name.upper()}: "
    return ""


def _title_strip_prefixes_for(entry: Mapping[str, Any]) -> tuple[str, ...]:
    raw = entry.get("shorts_title_strip_prefixes")
    if isinstance(raw, (list, tuple)) and raw:
        return tuple(str(value).casefold() for value in raw)
    names = [str(entry.get("display_name", "")).strip()]
    names.extend(str(alias) for alias in entry.get("aliases") or [])
    normalized = sorted({name.casefold() for name in names if name}, key=len, reverse=True)
    if normalized:
        return tuple(normalized)
    return ()


def _hashtags_for(entry: Mapping[str, Any]) -> tuple[str, ...]:
    raw = entry.get("shorts_hashtags")
    if isinstance(raw, (list, tuple)) and raw:
        return tuple(str(tag) for tag in raw)
    generic = entry.get("hashtags")
    if isinstance(generic, (list, tuple)) and generic:
        return tuple(str(tag).lower() for tag in generic)
    return ()


class ShortsMetadataError(ValueError):
    """Raised when the candidate cannot produce gate-compliant metadata."""


def tag_list_cost(tags: Sequence[str]) -> int:
    """Characters YouTube charges for a tag list.

    Tags containing a space travel quoted, costing two extra characters each,
    and the separating commas count. Ignoring this yields HTTP 400 invalidTags
    at upload time, after the package was already approved.
    """
    if not tags:
        return 0
    return sum(len(tag) + (2 if " " in tag else 0) for tag in tags) + len(tags) - 1


def fit_tags(candidates: Sequence[str], *, budget: int = TAG_LIST_MAX_CHARS) -> list[str]:
    """Keep tags in priority order while the real YouTube budget allows."""
    selected: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        tag = str(raw).strip()
        key = tag.casefold()
        if not tag or key in seen:
            continue
        if tag_list_cost([*selected, tag]) > budget:
            continue
        selected.append(tag)
        seen.add(key)
    return selected



def _hashtag_block(hashtags: Sequence[str], max_hashtags: int) -> str:
    return " ".join(hashtags[: max(0, max_hashtags)])


def build_description(
    *,
    factual_summary: str,
    cta: str,
    body: str | None = None,
    max_hashtags: int = DEFAULT_MAX_HASHTAGS,
    game: str | None = None,
) -> str:
    """Open with the factual summary verbatim and close with the exact CTA.

    The verbatim opening is what satisfies the gate requiring the marker summary
    inside the description. It only reads naturally when the marker summary is
    itself written in Brazilian Portuguese.

    `game` selects the hashtag block via series_templates.yaml.
    """
    if body is None:
        from src.application.services.channel_profile import load_channel_profile

        platform = load_channel_profile().platform
        body = f"Gameplay real de {platform}, direto da live, sem corte de enfeite."
    summary = str(factual_summary).strip()
    action = str(cta).strip()
    if not summary:
        raise ShortsMetadataError("factual_summary is required")
    if not action:
        raise ShortsMetadataError("cta is required")
    if len(action) > CTA_MAX_CHARS:
        raise ShortsMetadataError(
            f"cta must contain at most {CTA_MAX_CHARS} characters: {len(action)}"
        )
    reserved = len(_TITLE_HASHTAGS)
    hashtags = _hashtags_for(_series_entry(game))
    block = _hashtag_block(hashtags, max(0, max_hashtags - reserved))
    parts = [summary, str(body).strip(), action, block]
    return ensure_links_block("\n\n".join(part for part in parts if part))


def build_title(
    *,
    event_headline: str,
    max_chars: int = TITLE_MAX_CHARS,
    game: str | None = None,
) -> str:
    """Use the configured media profile, then the observed event, then #shorts.

    Convention decided on 2026-11-09 for every format of the channel. If the
    headline already carries the game name, it is stripped so the prefix is
    never duplicated. The event is truncated to fit; the prefix and suffix never are.

    `game` selects the title prefix/dedup list via series_templates.yaml.
    """
    headline = " ".join(str(event_headline).split()).strip()
    if not headline:
        raise ShortsMetadataError("event_headline is required")
    entry = _series_entry(game)
    lowered = headline.casefold()
    for redundant in _title_strip_prefixes_for(entry):
        if lowered.startswith(redundant):
            headline = headline[len(redundant):].lstrip(" :-|").strip()
            break
    if not headline:
        raise ShortsMetadataError("event_headline has no event after the game name")
    headline = headline.upper()
    prefix = _title_prefix_for(entry)
    suffix = " " + " ".join(_TITLE_HASHTAGS)
    title = f"{prefix}{headline}{suffix}"
    if len(title) > max_chars:
        room = max_chars - len(prefix) - len(suffix)
        if room <= 0:
            raise ShortsMetadataError("title prefix and hashtags leave no room for the event")
        title = f"{prefix}{headline[:room].rstrip()}{suffix}"
    return title


def _verified_terms(research: Mapping[str, Any]) -> list[str]:
    terms: list[str] = []
    for entry in research.get("verified_keywords", []) or []:
        if isinstance(entry, Mapping):
            term = str(entry.get("term", "")).strip()
            if term:
                terms.append(term)
    return terms


def _research_evidence_for(term: str, research: Mapping[str, Any]) -> list[str]:
    for entry in research.get("verified_keywords", []) or []:
        if not isinstance(entry, Mapping):
            continue
        if str(entry.get("term", "")).strip().casefold() == term.casefold():
            return [str(value) for value in entry.get("evidence_ids", []) or []]
    return []


def build_shorts_metadata(
    candidate: Mapping[str, Any],
    research: Mapping[str, Any],
    *,
    event_headline: str,
    cta: str,
    related_video_id: str,
    tag_candidates: Sequence[str],
    primary_keyword: str | None = None,
    max_hashtags: int = DEFAULT_MAX_HASHTAGS,
    game: str | None = None,
) -> dict[str, Any]:
    """Assemble one metadata record that clears every documented gate.

    `game` picks the series_templates.yaml packaging entry; when omitted it
    uses the candidate's own per-media `game` field and configured defaults.
    """
    resolved_game = game if game is not None else candidate.get("game")
    summary = str(candidate.get("factual_summary", "")).strip()
    promise_ids = [
        str(beat["evidence_id"])
        for beat in candidate.get("visual_beats", []) or []
        if isinstance(beat, Mapping)
        and beat.get("type") in {"climax", "payoff"}
        and beat.get("evidence_id")
    ]
    if not promise_ids:
        raise ShortsMetadataError(
            "candidate has no climax or payoff frame evidence to back the promise"
        )
    marker_evidence_id = str(candidate.get("marker_evidence_id", "")).strip()
    if not marker_evidence_id:
        raise ShortsMetadataError("candidate has no marker_evidence_id")

    terms = _verified_terms(research)
    keyword = str(primary_keyword or "").strip()
    if not keyword:
        keyword = next((term for term in terms if term.casefold() != "ps5"), "")
    if not keyword:
        raise ShortsMetadataError("research snapshot carries no verified keyword")
    evidence_ids = _research_evidence_for(keyword, research)
    if not evidence_ids:
        raise ShortsMetadataError(
            f"verified keyword '{keyword}' carries no research evidence IDs"
        )

    description = build_description(
        factual_summary=summary,
        cta=cta,
        max_hashtags=max_hashtags,
        game=resolved_game,
    )
    tags = fit_tags(tag_candidates)
    if not tags:
        raise ShortsMetadataError("no tag fits the YouTube budget")

    return {
        "candidate_id": str(candidate["candidate_id"]),
        "title": build_title(event_headline=event_headline, game=resolved_game),
        "description": description,
        "tags": tags,
        "cta": str(cta).strip(),
        "related_video_id": str(related_video_id).strip(),
        "layout_mode": "honest_graphic",
        "metadata_factual": True,
        "factual_evidence_ids": [marker_evidence_id],
        "packaging_promise_evidence_ids": promise_ids,
        "seo": {
            "primary_keyword": keyword,
            "supporting_keywords": [term for term in terms if term != keyword],
            "evidence_ids": evidence_ids,
            "metric_claims": [],
        },
        "music": {"mode": "none", "track_id": None},
        "generated": True,
        "tag_list_cost": tag_list_cost(tags),
        "hashtag_count": len(re.findall(r"#\w+", description)),
    }
