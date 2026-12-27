"""Checkpointable daily market research and evidence-grounded live metadata.

This module performs read-only collection through an injected YouTube client.
vidIQ is a separate opt-in operation and is never called by collection.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_editorial import (
    build_editorial_description,
    live_opening_line,
    pick_own_videos,
)
from src.application.services.shorts_metadata_generator import tag_list_cost as _tag_cost

MAX_REFERENCE_AGE_DAYS = 365
YOUTUBE_TITLE_LIMIT = 100
YOUTUBE_DESCRIPTION_LIMIT = 5_000

YOUTUBE_TAGS_LIMIT = 500

# Owner-approved live-only audience vocabulary (specs 023/024/026/028).
# Portable even when the private profile is stale.
_BERTO_LIVE_AFFINITY = (
    "arma reforger pvp",
    "pvp",
    "arma 3",
    "arma 4",
    "squad",
    "bellum",
    "hell let loose",
    "ready or not",
    "escape from tarkov",
    "gray zone warfare",
    "tarkov",
    "dayz",
    "insurgency sandstorm",
    "ghost recon",
)
_BERTO_LIVE_CORE = (
    "arma reforger brasil",
    "arma reforger ao vivo",
    "arma reforger ps5",
    "arma reforger pve",
    "j4ckass",
    "berto rcsb plays",
    *_BERTO_LIVE_AFFINITY[:10],
    "milsim",
    "simulador militar",
    "jogos de guerra",
    "jogos de tiro",
    "fps tatico",
    "tactical shooter",
    "gameplay",
    "games",
    "gaming",
    "videogames",
    "geek",
    "hardcore gaming",
    "gameplay ps5",
)
_BERTO_LIVE_HASHTAGS = (
    "#jogosdeguerra",
    "#games",
    "#fps",
)
_BERTO_LIVE_AUDIENCE = (
    "Curte jogos de tiro, simuladores militares e gameplay tático? "
    "Se você gosta de Arma 3, Arma 4, Squad, Bellum, Hell Let Loose, Ready or Not, "
    "Escape from Tarkov, Gray Zone Warfare, DayZ, Insurgency Sandstorm ou Ghost Recon, "
    "chega junto para conhecer a comunidade de Arma Reforger. "
    "Esses jogos são referências de público, não os jogos desta transmissão. "
    "Quem prefere PvP e quem procura PvE pode conversar no chat sobre as diferenças "
    "entre os estilos; o modo desta live é apenas o que estiver confirmado no cenário. "
    "O espaço é para games, cultura geek e diversão em equipe."
)
_STOPWORDS = {
    "arma",
    "gameplay",
    "live",
    "ps5",
    "vivo",
    "the",
    "and",
    "with",
    "for",
    "uma",
    "com",
    "para",
    "dos",
    "das",
    "que",
    "por",
    "from",
    "this",
}
# Real-world tags that do not belong on this channel: it is a Brazilian PvE
# community server and the contract forbids political topics, so war-news and
# politics terms are never promoted into the packaging even when competitors
# rank with them.
_TAG_EXCLUSIONS = re.compile(
    r"\b(?:r[uú]ssia|russian?|ucr[aâ]nia|ukraine|ukrainian|israel|palestin\w*|hamas|"
    r"putin|zelensk\w*|trump|bolsonaro|lula|pol[ií]tica|politics|guerra real)\b",
    re.IGNORECASE,
)
_MAX_REFERENCE_TAG_KEYWORDS = 60


def _reference_tag_keywords(
    references: list[dict], *, exclude_terms: set[str]
) -> list[dict[str, Any]]:
    """Rank the real ``tags`` field of market references by distinct-channel reuse.

    Reference titles only expose single tokens; the ``tags`` the competing
    channels actually ship are multi-word search phrases. They are evidence
    collected from `videos.list`, so they stay traceable to the reference IDs.
    """
    occurrences: Counter[str] = Counter()
    channels: dict[str, set[str]] = {}
    display: dict[str, str] = {}
    for reference in references:
        channel = str(reference.get("channel_id") or "")
        for raw in reference.get("tags") or []:
            tag = _clean_text(raw)
            if not tag or len(tag.encode("utf-8")) > 100:
                continue
            key = tag.casefold()
            if _TAG_EXCLUSIONS.search(key):
                continue
            if any(term and term in key for term in exclude_terms):
                continue
            occurrences[key] += 1
            channels.setdefault(key, set()).add(channel)
            display.setdefault(key, tag)
    ranked = sorted(occurrences, key=lambda key: (-len(channels[key]), -occurrences[key], key))
    return [
        {
            "keyword": display[key],
            "mention_count": occurrences[key],
            "channel_count": len(channels[key]),
            "priority": 2,
            "source": "YOUTUBE_REFERENCE_TAGS",
        }
        for key in ranked[:_MAX_REFERENCE_TAG_KEYWORDS]
    ]


_BR_CHANNEL_DECLARATION = re.compile(
    r"\b(?:canal brasileiro|criador brasileiro|criadora brasileira|"
    r"sou brasileir[oa]|somos brasileir[oa]s|"
    r"(?:canal|criador|criadora) (?:do|no) Brasil|"
    r"(?:canal |criador |criadora )?sediad[oa] no Brasil|"
    r"based in Brazil|Brazilian (?:gaming channel|content creator))\b",
    re.IGNORECASE,
)


def _channel_country_evidence(channel: dict | None) -> dict:
    snippet = (channel or {}).get("snippet") or {}
    raw = snippet.get("country")
    country = raw.strip().upper() if isinstance(raw, str) else ""
    if re.fullmatch(r"[A-Z]{2}", country):
        return {"country": country, "status": "DECLARED", "basis": "channels.snippet.country"}
    declared = _BR_CHANNEL_DECLARATION.search(str(snippet.get("description") or ""))
    if declared:
        return {
            "country": "BR",
            "status": "SELF_DECLARED",
            "basis": "channels.snippet.description",
            "quote": declared.group(),
        }
    return {"country": None, "status": "NOT_DECLARED" if channel else "NOT_RETURNED"}


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _error(exc: BaseException) -> dict[str, str]:
    return {"status": "UNAVAILABLE", "reason": type(exc).__name__}


def _transient_search_error(exc: Exception) -> bool:
    from src.infrastructure.youtube.youtube_client import TransientYouTubeError

    status = getattr(getattr(exc, "resp", None), "status", None)
    return isinstance(exc, (TimeoutError, ConnectionError, TransientYouTubeError)) or status in {
        429,
        500,
        502,
        503,
        504,
    }


def _published_recently(value: Any, *, now: datetime) -> bool:
    if not value:
        return False
    try:
        published = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        age = now - published.astimezone(UTC)
        return timedelta(0) <= age <= timedelta(days=MAX_REFERENCE_AGE_DAYS)
    except (TypeError, ValueError):
        return False


def _select_references(
    rows: list[dict[str, Any]],
    *,
    market: str,
    channel_id: str,
    observed_at: str,
    existing: list[dict[str, Any]],
    exclude_channels: set[str],
    now: datetime,
    limit: int = 10,
) -> tuple[list[dict[str, Any]], set[str]]:
    selected: list[dict[str, Any]] = []
    used_channels = set(exclude_channels)
    candidates = [*existing, *rows]
    # Search is relevance ordered; prefer the first current result per channel.
    for item in candidates:
        video_id = str(item.get("video_id") or "").strip()
        ref_channel = str(item.get("channel_id") or "").strip()
        title = str(item.get("title") or "").strip()
        published_at = item.get("published_at")
        if not video_id or not ref_channel or not title or ref_channel == channel_id:
            continue
        if ref_channel in used_channels or not _published_recently(published_at, now=now):
            continue
        country = item.get("channel_country")
        country_status = item.get("channel_country_status")
        # For UNVERIFIED bucket, accept channels without proper country declaration.
        if market == "UNVERIFIED":
            if country_status not in {"NOT_DECLARED", "NOT_RETURNED"}:
                continue
        else:
            # For BR/INTERNATIONAL, require explicit country status.
            if country_status not in {"DECLARED", "SELF_DECLARED"} or not isinstance(country, str):
                continue
            if (country == "BR") != (market == "BR"):
                continue
        entry = {
            "channel_id": ref_channel,
            "channel_title": item.get("channel_title") or item.get("channel"),
            "market": market,
            "search_cohort": item.get("search_cohort") or market,
            "search_region": item.get("search_region"),
            "search_language": item.get("search_language"),
            "observed_at": item.get("observed_at") or observed_at,
            "published_at": published_at,
            "live_broadcast_content": item.get("live_broadcast_content"),
            "thumbnail": item.get("thumbnail"),
            "title": title,
            "url": item.get("url") or f"https://www.youtube.com/watch?v={video_id}",
            "video_id": video_id,
        }
        if isinstance(item.get("metrics"), dict):
            entry["metrics"] = item["metrics"]
        for field in (
            "channel_country",
            "channel_country_status",
            "channel_country_evidence",
            "declared_video_language",
            "declared_video_language_status",
        ):
            if item.get(field) is not None:
                entry[field] = item[field]
        selected.append(entry)
        used_channels.add(ref_channel)
        if len(selected) == limit:
            break
    return selected, used_channels


def owner_history_rejection(
    video_id: str, actual_channel_id: object, expected_channel_id: str, observed_at: str
) -> dict | None:
    """Retain explicit foreign identity evidence without treating it as own history."""
    if actual_channel_id in (None, expected_channel_id):
        return None
    return {
        "video_id": video_id,
        "reason": "VIDEOS_LIST_CHANNEL_MISMATCH",
        "actual_channel_id": actual_channel_id,
        "observed_at": observed_at,
    }


async def collect_daily_research(
    yt: Any,
    *,
    channel_id: str,
    game: str,
    platform: str,
    previous: dict | None = None,
    context: dict | None = None,
) -> dict:
    """Collect own history/analytics and up to 10 distinct current channels per market.

    Failures are represented as checkpointable evidence. Passing the returned
    object as ``previous`` reuses valid references and resumes missing portions.
    """
    from src.infrastructure.trends.youtube_search_provider import SearchProvider

    previous = previous if isinstance(previous, dict) else {}
    observed_at = _iso_now()
    now = datetime.now(UTC)
    history: list[dict[str, Any]] = []
    history_rejections: list[dict[str, Any]] = []
    history_error: dict[str, str] | None = None
    owner: Any | None = None
    owner_verified = False
    try:
        if not hasattr(yt, "get_authenticated_channel"):
            raise RuntimeError("authenticated_channel_validation_unavailable")
        owner = await yt.get_authenticated_channel()
        actual_owner_id = str(getattr(owner, "youtube_channel_id", "") or "")
        owner_verified = bool(channel_id and actual_owner_id == channel_id)
        if not owner_verified:
            history_error = {"status": "UNAVAILABLE", "reason": "authenticated_channel_mismatch"}
        else:
            uploads = getattr(owner, "uploads_playlist_id", None)
            videos, _pages = await yt.list_channel_videos(uploads) if uploads else ([], 0)
            ids = [
                str(video.youtube_video_id)
                for video in videos[:25]
                if getattr(video, "youtube_video_id", None)
            ]
            enriched = await yt.enrich_video_metadata(ids) if ids else {}
            for video in videos[:25]:
                video_id = str(getattr(video, "youtube_video_id", "") or "")
                details = enriched.get(video_id)
                if details is None:
                    continue
                detail_channel_id = getattr(details, "channel_id", None)
                rejection = owner_history_rejection(
                    video_id, detail_channel_id, channel_id, observed_at
                )
                if rejection is not None:
                    history_rejections.append(rejection)
                    continue
                history_item = {
                    "video_id": video_id,
                    "channel_id": detail_channel_id,
                    "title": getattr(details, "title", None) or getattr(video, "title", ""),
                    "privacy_status": getattr(details, "privacy_status", None),
                    "published_at": getattr(details, "published_at", None)
                    or getattr(video, "published_at", None),
                    "duration_seconds": getattr(details, "duration_seconds", None),
                    "views": getattr(details, "view_count", None),
                    "likes": getattr(details, "like_count", None),
                    "comments": getattr(details, "comment_count", None),
                    "tags": getattr(details, "tags", None),
                    "thumbnails": getattr(details, "thumbnails", None),
                    "live_broadcast_content": getattr(details, "live_broadcast_content", None),
                    "live_actual_start": getattr(details, "live_actual_start", None),
                    "live_actual_end": getattr(details, "live_actual_end", None),
                }
                history_item["format_evidence"] = _classify_reference_format(
                    history_item, history_item
                )
                history.append(history_item)
    except Exception as exc:
        history_error = _error(exc)
    history_ids = [str(row.get("video_id")) for row in history if row.get("video_id")]

    analytics: dict[str, Any] = {
        "status": "UNAVAILABLE",
        "provider": "YOUTUBE_ANALYTICS",
        "reason": "not_collected",
    }
    try:
        if not owner_verified:
            raise RuntimeError("owner_channel_not_verified")
        from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient

        end = date.today() - timedelta(days=2)
        rows = (
            await YouTubeAnalyticsClient(yt.credentials).get_video_metrics(
                history_ids[:25], end - timedelta(days=27), end
            )
            if history_ids
            else []
        )
        analytics = {
            "status": "AVAILABLE" if rows else "EMPTY",
            "provider": "YOUTUBE_ANALYTICS",
            "fetched_at": observed_at,
            "window_days": 28,
            "recent_videos": rows,
        }
    except Exception as exc:
        analytics = {**_error(exc), "provider": "YOUTUBE_ANALYTICS"}

    base_game = " ".join(str(game).split())
    base_platform = " ".join(str(platform).split())
    confirmed_map = _clean_text((context or {}).get("map"))
    confirmed_mode = _clean_text((context or {}).get("mode"))
    refinement = " ".join(part for part in (confirmed_map, confirmed_mode) if part)
    br_queries = [
        (f'"{base_game}" Brasil português {base_platform} gameplay live', "BR", "pt"),
        (f'"{base_game}" {base_platform} operação gameplay ao vivo', "BR", "pt"),
        (f'"{base_game}" {refinement} gameplay ao vivo', "BR", "pt"),
        (f'"{base_game}" servidor brasileiro', "BR", "pt"),
        (f'"{base_game}" PT-BR', "BR", "pt"),
        (f'"{base_game}" Brasil', "BR", "pt"),
        (f'"{base_game}" português iniciante', "BR", "pt"),
    ]
    international_queries = [
        (f'"{base_game}" {base_platform} gameplay live stream', "US", "en"),
        (f'"{base_game}" {refinement} gameplay', "CA", "en"),
        (f'"{base_game}" gameplay live stream highlights', "GB", "en"),
        (f'"{base_game}" {base_platform} gameplay', "AU", "en"),
        (f'"{base_game}" Gameplay Deutsch', "DE", "de"),
        (f'"{base_game}" {refinement} Deutsch', "DE", "de"),
        (f'"{base_game}" gameplay po polsku', "PL", "pl"),
        (f'"{base_game}" {base_platform} polska', "PL", "pl"),
        (f'"{base_game}" Gameplay français', "FR", "fr"),
        (f'"{base_game}" {refinement} français', "FR", "fr"),
        (f'"{base_game}" gameplay español', "ES", "es"),
        (f'"{base_game}" {base_platform} gaming español', "MX", "es"),
        (f'"{base_game}" gameplay česky', "CZ", "cs"),
        (f'"{base_game}" gameplay italiano', "IT", "it"),
    ]
    search = SearchProvider(yt)
    search_provenance: list[dict[str, Any]] = []

    country_evidence: dict[str, dict[str, Any]] = {}
    country_requests: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []

    async def add_candidates(rows: list[dict[str, Any]]) -> None:
        valid = [row for row in rows if isinstance(row, dict)]
        ids = list(
            dict.fromkeys(
                str(row.get("channel_id") or "").strip()
                for row in valid
                if str(row.get("channel_id") or "").strip()
                and str(row.get("channel_id") or "").strip() != channel_id
                and str(row.get("channel_id") or "").strip() not in country_evidence
            )
        )
        for offset in range(0, len(ids), 50):
            batch = ids[offset : offset + 50]
            try:
                service = getattr(yt, "service", None)
                if service is None:
                    raise RuntimeError("channel_lookup_unavailable")
                request = service.channels().list(part="snippet", id=",".join(batch))
                response = await asyncio.to_thread(request.execute)
                returned = {
                    str(item.get("id")): item
                    for item in response.get("items", [])
                    if isinstance(item, dict) and str(item.get("id") or "") in batch
                }
                for identifier in batch:
                    country_evidence[identifier] = _channel_country_evidence(
                        returned.get(identifier)
                    )
                country_requests.append({"status": "AVAILABLE", "count": len(batch)})
            except Exception as exc:
                for identifier in batch:
                    country_evidence[identifier] = {"country": None, "status": "UNAVAILABLE"}
                country_requests.append({**_error(exc), "count": len(batch)})
        for row in valid:
            identifier = str(row.get("channel_id") or "").strip()
            evidence = country_evidence.get(identifier, {})
            candidates.append(
                {
                    **row,
                    "channel_country": evidence.get("country"),
                    "channel_country_status": evidence.get("status", "UNAVAILABLE"),
                    "channel_country_evidence": evidence,
                }
            )

    def select() -> tuple[list[dict], list[dict], list[dict]]:
        brazilian, used = _select_references(
            candidates,
            market="BR",
            channel_id=channel_id,
            observed_at=observed_at,
            existing=[],
            exclude_channels=set(),
            now=now,
        )
        international, used = _select_references(
            candidates,
            market="INTERNATIONAL",
            channel_id=channel_id,
            observed_at=observed_at,
            existing=[],
            exclude_channels=used,
            now=now,
        )
        unverified, _ = _select_references(
            candidates,
            market="UNVERIFIED",
            channel_id=channel_id,
            observed_at=observed_at,
            existing=[],
            exclude_channels=used,
            now=now,
        )
        return brazilian, international, unverified

    for market, query_specs in (("BR", br_queries), ("INTERNATIONAL", international_queries)):
        for query, region, language in query_specs:
            br, international, unverified = select()
            if len(br if market == "BR" else international) >= 10:
                break
            failures = []
            for attempt in range(1, 4):
                try:
                    rows = await search.search_strict(
                        query,
                        region=region,
                        language=language,
                        max_results=50,
                        order="relevance",
                        video_duration="any",
                    )
                except Exception as exc:
                    failures.append(_error(exc)["reason"])
                    if attempt == 3 or not _transient_search_error(exc):
                        rows, state = [], "UNAVAILABLE"
                        break
                    await asyncio.sleep(attempt)
                else:
                    rows = [
                        {
                            **row,
                            "search_cohort": market,
                            "search_region": region,
                            "search_language": language,
                        }
                        for row in rows
                        if isinstance(row, dict)
                    ]
                    state = "AVAILABLE" if rows else "EMPTY"
                    break
            search_provenance.append(
                {
                    "source": f"YOUTUBE_SEARCH_{market}",
                    "query": query,
                    "search_cohort": market,
                    "region": region,
                    "relevance_language": language,
                    "asserts_channel_country": False,
                    "observed_at": observed_at,
                    "status": state,
                    "attempts": attempt,
                    "attempt_errors": failures,
                    **({"reason": failures[-1]} if state == "UNAVAILABLE" else {}),
                }
            )
            await add_candidates(rows)

    # Revalidate checkpoint channels and require matching research context.
    if all(
        previous.get(key) == value
        for key, value in (("channel_id", channel_id), ("game", game), ("platform", platform))
    ):
        for key in ("brazilian_references", "international_references", "unverified_references"):
            prior = previous.get(key, [])
            if isinstance(prior, list):
                await add_candidates(prior)
    br, international, unverified = select()
    references = [*br, *international]
    reference_ids = list(dict.fromkeys(str(ref["video_id"]) for ref in references))
    enrichment_error: dict[str, str] | None
    try:
        enriched = await yt.enrich_video_metadata(reference_ids) if reference_ids else {}
    except Exception as exc:
        enriched = {}
        enrichment_error = _error(exc)
    else:
        enrichment_error = None

    country_status = (
        "UNAVAILABLE"
        if any(r["status"] == "UNAVAILABLE" for r in country_requests)
        else "AVAILABLE"
        if country_requests
        else "EMPTY"
    )

    async def process_reference(reference: dict[str, Any]) -> dict[str, Any]:
        item = dict(reference)
        details = enriched.get(item["video_id"])
        if details is not None:
            metrics = {
                "comments": getattr(details, "comment_count", None),
                "duration_seconds": getattr(details, "duration_seconds", None),
                "likes": getattr(details, "like_count", None),
                "views": getattr(details, "view_count", None),
                "default_language": getattr(details, "default_language", None),
                "status": "AVAILABLE",
            }
        else:
            metrics = {
                **(enrichment_error or {"status": "UNAVAILABLE", "reason": "video_not_returned"})
            }
        item["metrics"] = metrics
        if details is not None:
            item.update(
                live_broadcast_content=getattr(details, "live_broadcast_content", None)
                or item.get("live_broadcast_content"),
                live_actual_start=getattr(details, "live_actual_start", None),
                live_actual_end=getattr(details, "live_actual_end", None),
            )
        item["tags"] = getattr(details, "tags", None)
        item["thumbnails"] = getattr(details, "thumbnails", None)
        item["relevance_basis"] = "YOUTUBE_RELEVANCE_ORDERED_GAME_QUERY"
        item["keywords"] = list(
            dict.fromkeys(
                word
                for word in re.findall(r"[a-zà-ÿ0-9]+", item["title"].casefold())
                if len(word) > 2 and word not in _STOPWORDS
            )
        )[:12]
        item["declared_video_language"] = metrics.get("default_language")
        item["declared_video_language_status"] = (
            "UNAVAILABLE"
            if metrics.get("status") == "UNAVAILABLE"
            else "DECLARED"
            if metrics.get("default_language")
            else "NOT_DECLARED"
        )
        item["format_evidence"] = _classify_reference_format(item, metrics)
        return item

    processed = await asyncio.gather(*(process_reference(ref) for ref in references))
    br_count = len(br)
    intl_count = len(international)
    br = processed[:br_count]
    international = processed[br_count : br_count + intl_count]
    unverified = processed[br_count + intl_count :]
    all_refs = [*br, *international]
    format_comparisons = _format_comparisons(all_refs)
    own_format_comparisons = _format_comparisons(history)
    own_metrics = [
        {
            "name": "recent_video_count",
            "source": "CHANNEL_HISTORY",
            "status": "MEASURED" if history else "UNAVAILABLE",
            "value": len(history) if history else None,
        },
    ]
    for format_name, group in own_format_comparisons.items():
        view_summary = group["metrics"]["views"]
        own_metrics.append(
            {
                "name": f"recent_average_views_{format_name}",
                "source": "CHANNEL_HISTORY",
                "status": "MEASURED" if view_summary["mean"] is not None else "UNAVAILABLE",
                "value": view_summary["mean"],
                "sample_count": view_summary["sample_count"],
            }
        )
    terms = Counter(
        token
        for ref in all_refs
        for token in re.findall(r"[a-zà-ÿ0-9]+", str(ref.get("title", "")).casefold())
        if len(token) > 2 and token not in _STOPWORDS
    )
    # Competitor channel names are their brand, never our search phrases.
    brand_terms = {
        token
        for ref in all_refs
        for token in re.findall(r"[a-zà-ÿ0-9]+", str(ref.get("channel_title", "")).casefold())
        if len(token) > 3 and token not in _STOPWORDS
    }
    keywords = [
        *_reference_tag_keywords(all_refs, exclude_terms=brand_terms),
        *(
            {
                "keyword": word,
                "mention_count": count,
                "priority": 1,
                "source": "YOUTUBE_SEARCH_TITLES",
            }
            for word, count in terms.most_common(15)
        ),
    ]
    provenance = [
        *search_provenance,
        {
            "source": "CHANNEL_HISTORY",
            "observed_at": observed_at,
            "status": "AVAILABLE" if history else "UNAVAILABLE",
            "owner_channel_id": getattr(owner, "youtube_channel_id", None),
            **(history_error or {}),
        },
        {
            "source": "YOUTUBE_ANALYTICS",
            "observed_at": analytics.get("fetched_at", observed_at),
            "status": analytics.get("status"),
            **({"reason": analytics["reason"]} if analytics.get("reason") else {}),
        },
        {
            "source": "CHANNEL_COUNTRY_DECLARATION",
            "observed_at": observed_at,
            "status": country_status,
            "declared_count": sum(e["status"] == "DECLARED" for e in country_evidence.values()),
            "self_declared_count": sum(
                e["status"] == "SELF_DECLARED" for e in country_evidence.values()
            ),
            "unknown_count": sum(not e.get("country") for e in country_evidence.values()),
            "channel_evidence": [
                {"channel_id": identifier, **evidence}
                for identifier, evidence in country_evidence.items()
            ],
            "requests": country_requests,
            "search_region_is_not_channel_country": True,
        },
    ]
    complete = owner_verified and len(br) >= 10 and len(international) >= 10
    return {
        "channel_id": channel_id,
        "game": game,
        "platform": platform,
        "generated_at": observed_at,
        "brazilian_references": br,
        "international_references": international,
        "unverified_references": unverified,
        "own_history": history,
        "own_history_rejections": history_rejections,
        "own_metrics": own_metrics,
        "youtube_analytics": analytics,
        "keywords": keywords,
        "provenance": provenance,
        "format_comparisons": format_comparisons,
        "own_format_comparisons": own_format_comparisons,
        "coverage": {
            "br": len(br),
            "international": len(international),
            "unverified": len(unverified),
            "target": 10,
        },
        "evidence": {
            "channel_history": own_metrics,
            "youtube_analytics": analytics,
            "market_references": {"brazilian": len(br), "international": len(international)},
        },
        "counts": {
            "brazilian_references": len(br),
            "international_references": len(international),
            "unverified_references": len(unverified),
            "own_history": len(history),
        },
        "complete": complete,
        "checkpointable": True,
        "partial_failures": [p for p in provenance if p["status"] in {"UNAVAILABLE", "EMPTY"}]
        + [
            {
                "source": f"{market}_REFERENCE_ENRICHMENT",
                "video_id": ref["video_id"],
                "reason": ref["metrics"].get("reason"),
            }
            for market, refs in (("BR", br), ("INTERNATIONAL", international))
            for ref in refs
            if ref.get("metrics", {}).get("status") == "UNAVAILABLE"
        ],
        "vidiq": previous.get(
            "vidiq", {"status": "NOT_REQUESTED", "used": False, "cost_receipts": []}
        ),
        "vidiq_research": previous.get("vidiq_research", {}),
    }


_LIVE_TITLE_HINTS = ("live", "ao vivo", "livestream", "live stream", "transmissão")
_EDIT_TITLE_HINTS = (
    "highlights",
    "highlight",
    "montage",
    "edit",
    "gameplay",
    "full match",
    "longplay",
)
_SHORT_TITLE_HINTS = ("#shorts", "shorts", "short clip")


def _classify_reference_format(
    reference: dict[str, Any], metrics: dict[str, Any]
) -> dict[str, Any]:
    from src.application.services.live_format_evidence import completed_live_interval

    if completed_live_interval(reference) is not None:
        return {"format": "live", "basis": "YOUTUBE_LIVE_STREAMING_DETAILS"}
    title = str(reference.get("title") or "").casefold()
    broadcast = str(reference.get("live_broadcast_content") or "").casefold()
    duration = metrics.get("duration_seconds")
    try:
        seconds = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        seconds = None
    if broadcast in {"live", "upcoming", "completed"} or any(
        word in title for word in _LIVE_TITLE_HINTS
    ):
        return {
            "format": "live",
            "basis": "YOUTUBE_BROADCAST_STATUS"
            if broadcast in {"live", "upcoming", "completed"}
            else "TITLE_LIVE_MARKER",
        }
    if (
        seconds is not None
        and 0 < seconds <= 180
        and any(word in title for word in _SHORT_TITLE_HINTS)
    ):
        return {"format": "short", "basis": "TITLE_SHORT_MARKER_AND_MEASURED_DURATION"}
    if any(word in title for word in _EDIT_TITLE_HINTS):
        return {"format": "edited_video", "basis": "TITLE_FORMAT_MARKER"}
    return {"format": "unclassified", "basis": "INSUFFICIENT_FORMAT_EVIDENCE"}


def _format_comparisons(references: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for ref in references:
        kind = ref.get("format_evidence", {}).get("format", "unclassified")
        if kind == "unclassified":
            continue
        grouped.setdefault(kind, []).append(ref)
    output = {}
    for kind, rows in grouped.items():
        metric_summary = {}
        for field in ("views", "likes", "comments", "duration_seconds"):
            values: list[float] = []
            for row in rows:
                raw_metrics = row.get("metrics")
                metrics = raw_metrics if isinstance(raw_metrics, dict) else row
                value = metrics.get(field)
                if value is not None:
                    values.append(float(value))
            metric_summary[field] = {
                "sample_count": len(values),
                "mean": round(sum(values) / len(values), 2) if values else None,
            }
        output[kind] = {
            "sample_count": len(rows),
            "channel_ids": sorted({str(row.get("channel_id") or "unknown") for row in rows}),
            "metrics": metric_summary,
            "views_by_publication_age": _age_band_views(rows),
        }
    return output


def _age_band_views(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    now = datetime.now(UTC)
    grouped: dict[str, list[tuple[float, str]]] = {}
    for row in rows:
        published = row.get("published_at")
        metrics = row.get("metrics", row)
        views = metrics.get("views")
        if not _published_recently(published, now=now) or not isinstance(views, (int, float)):
            continue
        timestamp = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
        days = (now - timestamp.replace(tzinfo=timestamp.tzinfo or UTC)).days
        period = (
            "0–7" if days <= 7 else "8–30" if days <= 30 else "31–90" if days <= 90 else "91–365"
        )
        grouped.setdefault(period, []).append((float(views), str(row.get("video_id") or "")))
    return {
        band: {
            "sample_count": len(values),
            "mean": round(sum(views for views, _ in values) / len(values), 2),
            "leader_video_ids": [identifier for _, identifier in sorted(values, reverse=True)[:3]],
        }
        for band, values in grouped.items()
    }


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").replace("<", "").replace(">", "").split()).strip()


def _utf8_limit(value: str, limit: int) -> str:
    return value.encode("utf-8")[:limit].decode("utf-8", errors="ignore").rstrip()


def _vidiq_terms(research: dict) -> list[tuple[str, float]]:
    found: dict[str, float] = {}
    root = research.get("vidiq_research", {})

    def visit(value: Any, key_hint: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                key_lower = str(key).casefold()
                if key_lower in {"keyword", "term", "search_term"} and isinstance(child, str):
                    found[child] = max(found.get(child, 0), 1.5)
                elif key_lower in {
                    "keywords",
                    "terms",
                    "results",
                    "items",
                    "data",
                    "result",
                } or isinstance(child, (dict, list)):
                    visit(child, key_lower)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    raw = item.get("keyword") or item.get("term") or item.get("search_term")
                    if isinstance(raw, str):
                        try:
                            score = float(item.get("score") or 0)
                        except (TypeError, ValueError):
                            score = 0
                        found[raw] = max(found.get(raw, 0), 1.5 + score)
                    else:
                        visit(item, key_hint)
                elif isinstance(item, str) and key_hint in {"keywords", "terms"}:
                    found[item] = max(found.get(item, 0), 1.5)

    visit(root)
    return list(found.items())


def _fit_description(text: str, limit: int) -> str:
    """Trim to ``limit`` bytes on a paragraph boundary when possible."""
    if len(text.encode("utf-8")) <= limit:
        return text
    kept: list[str] = []
    for paragraph in text.split("\n\n"):
        candidate = "\n\n".join([*kept, paragraph])
        if len(candidate.encode("utf-8")) > limit:
            break
        kept.append(paragraph)
    fitted = "\n\n".join(kept).strip()
    return fitted or _utf8_limit(text, limit)


def _keyword_priority(entry: dict) -> int:
    """Priority of a research keyword; higher wins before the mention count."""
    try:
        return max(1, int(entry.get("priority") or 1))
    except (TypeError, ValueError):
        return 1


def _fold_terms(value: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", _clean_text(value).casefold())
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).split())


def _title_hook(title: str, game: str) -> str:
    """The title part that is not the series boilerplate (before/after `|`)."""
    parts = [part.strip(" 🇧🇷") for part in title.split("|")]
    for part in parts:
        if part and _fold_terms(game) not in _fold_terms(part):
            return _clean_text(part)
    return ""


def _niche_terms(platform: str) -> list[str]:
    """Spec 002 RF-02: genre-neutral gaming/geek terms plus the platform's own layer.

    They assert nothing about the session (no mode, no genre) and are appended
    only after the game's terms, when the 500-character budget still allows.
    """
    import yaml

    path = Path("config/knowledge/youtube_seo.yaml")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError:
        return []
    layers = data.get("niche_layers") or {}
    by_platform = layers.get("platform") or {}
    return [
        *(str(term) for term in by_platform.get(_clean_text(platform).casefold(), []) or []),
        *(str(term) for term in layers.get("universal") or []),
    ]


def _term_core(*, title: str, terms) -> list[str]:
    """Confirmed terms that appear in the title: they must also be in tags and description."""
    folded_title = _fold_terms(title)
    core = []
    for term in terms:
        key = _fold_terms(term or "")
        if key and key in folded_title and key not in core:
            core.append(key)
    return core


def _term_coverage(core: list[str], *, tags: list[str], description: str) -> dict:
    folded_tags = [_fold_terms(tag) for tag in tags]
    folded_description = _fold_terms(description)
    missing = [
        term
        for term in core
        if not any(term in tag for tag in folded_tags) or term not in folded_description
    ]
    return {"ok": not missing, "missing": missing}


def build_live_metadata(*, context: dict, research: dict) -> dict:
    """Build contextual metadata; configuration supplies conventions, context supplies claims."""
    from src.application.services.series_templates import SeriesTemplates

    game_raw = context.get("game") or research.get("game")
    game = _clean_text(game_raw)
    templates = SeriesTemplates.load()
    profile = templates.match(game) or {}
    display_game = _clean_text(profile.get("display_name") or game)
    # Profile defaults are conventions, not confirmation of today's server/map.
    platform = _clean_text(context.get("platform"))
    strict_live = (
        context.get("channel_id") or research.get("channel_id")
    ) == "UC6nfEaEIdeBvJzt_jTfE0Dw" and game.casefold() == "arma reforger"
    map_name = _clean_text(context.get("map"))
    server = _clean_text(context.get("server"))
    hook = _clean_text(context.get("hook"))
    campaign = _clean_text(context.get("campaign"))
    mode = _clean_text(context.get("mode"))
    reset = context.get("reset") is True
    language = _clean_text(context.get("language") or profile.get("language") or "pt-BR")
    audio_language = _clean_text(context.get("audio_language") or language)
    explicit_title = _clean_text(context.get("title"))
    comparison: dict = {}
    if strict_live:
        from src.application.services.learning.live_preparation import recent_live_comparison

        comparison = recent_live_comparison(research, exclude_id=context.get("live_id"))
    # Spec 002 RF-04: human titles from confirmed facts, ranked by the channel's
    # own winning title shapes, behind a gate (no bare template, no repeats).
    from src.application.services.daily_title import build_live_title

    title_info = (
        {"title": explicit_title, "title_source": "owner", "title_gate": True, "title_rejected": []}
        if explicit_title
        else build_live_title(
            context=context,
            display_game=display_game,
            platform=platform,
            series_patterns=list(profile.get("live_title_patterns") or []),
            own_history=(
                comparison["references"] if strict_live else list(research.get("own_history") or [])
            ),
            editorial_questions=strict_live,
        )
    )
    title = title_info["title"]
    title = _utf8_limit(_clean_text(title), YOUTUBE_TITLE_LIMIT)

    # Build description using layers and yaml template if available.
    # The hook is packaging copy for the title (often uppercase, often a
    # stake), so it never becomes the description's opening sentence: the
    # confirmed game/platform does, and the context block carries the facts.
    payoff = f"{display_game}{f' no {platform}' if platform else ''}"
    confirmed_context_parts = []
    if strict_live:
        confirmed_context_parts.append(f"Jogo desta transmissão: {payoff}")
    if map_name:
        confirmed_context_parts.append(f"Mapa confirmado: {map_name}")
    if campaign:
        confirmed_context_parts.append(f"Campanha desta sessão: {campaign}")
    if mode:
        confirmed_context_parts.append(f"Modo confirmado: {mode}")
    if reset and map_name:
        confirmed_context_parts.append(f"O mapa foi resetado durante a sessão em {map_name}")
    elif reset:
        confirmed_context_parts.append(
            "O mapa foi resetado durante a sessão; a transmissão acompanha a retomada a partir do estado atual"
        )
    if server:
        confirmed_context_parts.append(f"Servidor: {server}")
    context_block = ". ".join(confirmed_context_parts) + ("." if confirmed_context_parts else "")

    community_call = (
        f"Curtiu a live? Deixe o like, inscreva-se no {'Berto RCSB Plays | J4CKASS' if strict_live else load_channel_profile().signature} "
        "e ative o sino para saber quando a próxima live começar."
    )

    # Owner restored the live-only affinity policy, not factual claims.
    confirmed_mode = set(re.findall(r"[a-z0-9]+", mode.casefold()))
    confirmed_platform = platform.casefold()
    confirmed_crossplay = bool(re.search(r"\bcrossplay\b", server.casefold()))
    tag_rejections = {}

    def acceptable(term: str) -> bool:
        if not strict_live:
            return True
        folded = term.casefold().lstrip("#")
        tokens = set(re.findall(r"[^\W_]+", folded))
        compact = re.sub(r"[^\w]", "", folded)
        # Other games are a clearly worded audience comparison and backend
        # search affinity, not visible hashtags describing this broadcast.
        if term.startswith("#") and compact in {
            "arma3",
            "arma4",
            "squad",
            "bellum",
            "hellletloose",
            "readyornot",
            "escapefromtarkov",
            "grayzonewarfare",
            "tarkov",
            "dayz",
            "insurgencysandstorm",
            "ghostrecon",
        }:
            tag_rejections[term.casefold()] = "AUDIENCE_AFFINITY_ONLY"
            return False
        # Only exact owner-approved audience terms, not arbitrary competitor tags.
        if folded in _BERTO_LIVE_AFFINITY or term.casefold() in _BERTO_LIVE_HASHTAGS:
            return True
        if re.search(
            r"\b(?:arma\s*[34]|squad|bellum|hell let loose|ready or not|"
            r"escape from tarkov|gray zone warfare|tarkov|dayz|"
            r"insurgency sandstorm|ghost recon)\b",
            folded,
        ) or compact in {
            "arma3",
            "arma4",
            "hellletloose",
            "readyornot",
            "escapefromtarkov",
            "grayzonewarfare",
            "insurgencysandstorm",
            "ghostrecon",
        }:
            reason = "UNRELATED_GAME"
        elif (
            "pve" in tokens
            and "pve" not in confirmed_mode
            and "pvpve" not in confirmed_mode
            or (
                ("pvp" in tokens or "pvp" in compact)
                and "pvp" not in confirmed_mode
                and "pvpve" not in confirmed_mode
            )
        ):
            reason = "UNCONFIRMED_MODE"
        elif (
            (tokens & {"pc", "xbox"} or "xbox" in compact)
            and not confirmed_crossplay
            and not (tokens & set(confirmed_platform.split()))
            or ("ps5" in compact or "playstation" in compact)
            and confirmed_platform not in {"ps5", "playstation 5"}
        ):
            reason = "UNCONFIRMED_PLATFORM"
        else:
            return True
        tag_rejections[term.casefold()] = reason
        return False

    # Collect hashtags
    context_tokens = set(
        re.findall(
            r"[a-zà-ÿ0-9]+",
            " ".join((game, platform, map_name, server, hook, campaign, mode)).casefold(),
        )
    )
    # Match complete hashtag subjects, including the format and game aliases.
    subjects = [
        game,
        platform,
        map_name,
        server,
        mode,
        "ao vivo",
        f"{game} {platform}",
        f"gameplay {platform}",
        *profile.get("aliases", []),
    ]
    if "milsim" in profile.get("tags_core", []):
        subjects.append("milsim")
    hashtag_keys = {re.sub(r"[^\w]", "", value.casefold()) for value in subjects}
    selected_hashtags = (
        raw.lower()
        for raw in profile.get("hashtags", [])
        if isinstance(raw, str) and raw.startswith("#") and raw[1:].casefold() in hashtag_keys
    )
    market_hashtags = (
        raw.lower()
        for raw in profile.get("hashtags_market", [])
        if isinstance(raw, str) and raw.startswith("#") and acceptable(raw)
    )
    hashtags = list(
        dict.fromkeys(
            [
                *selected_hashtags,
                *market_hashtags,
                *(_BERTO_LIVE_HASHTAGS if strict_live else ()),
            ]
        )
    )

    if strict_live:
        hashtags = hashtags[:15]

    # Owner's first line (`--primeira-linha`, else title/scenario); "" keeps today's sentence.
    opening_scenario = _clean_text(context.get("scenario") or "")
    custom_opening = live_opening_line(
        primeira_linha=str(context.get("primeira_linha") or ""),
        owner_title=explicit_title or (title if strict_live and not opening_scenario else ""),
        scenario=opening_scenario,
        platform=platform if strict_live else load_channel_profile().platform or platform,
    )
    opening_call = custom_opening or f"Vem acompanhar {payoff} ao vivo!"
    details = context.get("description_details") or ()
    if isinstance(details, str):
        details = details.split("\n\n")
    # Spec 002 RF-03: the owner's scenario of the day is a confirmed fact.
    if scenario := _clean_text(context.get("scenario") or ""):
        details = [f"O cenário de hoje: {scenario.rstrip('.')}.", *details]
    paragraphs = [opening_call, context_block]
    paragraphs.extend(dict.fromkeys(_clean_text(detail) for detail in details if detail))

    live_template = profile.get("live_description_template")
    # A stale profile (e.g. generic PC) cannot assert a different console or
    # a PvE campaign for a session with an unconfirmed or different mode.
    # Prefer factual short copy over a long but false boilerplate.
    if strict_live and (
        not platform
        or _clean_text(profile.get("platform")).casefold() != platform.casefold()
        or "pve" not in confirmed_mode
        or "pvp" in confirmed_mode
    ):
        live_template = None
    # Spec 016: a channel without own history (no editorial description below) still
    # gets the long game template when the day's scenario/details are known.
    own_history = bool(research.get("own_history"))
    if live_template and ((mode and not details) or (details and not own_history)):
        search_terms: list[str] = []
        seen_terms: set[str] = set()
        curated = [_clean_text(raw) for raw in profile.get("tags_core", []) or []]
        if map_name:
            curated.insert(0, f"{display_game} {map_name}".strip())
        for term in curated:
            key = term.casefold()
            if not term or key in seen_terms or not acceptable(term):
                continue
            if len(", ".join([*search_terms, term])) > 300:
                break
            search_terms.append(term)
            seen_terms.add(key)
        seo_paragraph = f"Procurando por: {', '.join(search_terms)}." if search_terms else ""

        context_slot = "\n\n".join(
            filter(None, [context_block, *dict.fromkeys(_clean_text(d) for d in details if d)])
        )
        slots = {"payoff": opening_call, "context": context_slot, "cta": "", "hashtags": ""}
        if "{keywords}" in live_template:
            slots["keywords"] = seo_paragraph
        # Channel conventions do not establish the current server's capabilities.
        # Crossplay is an audience fact, never a claim that the footage is PC/Xbox.
        crossplay_slots = {
            "live_server_clause": f"no servidor {server}" if server else "em uma sessão online",
            "crossplay_heading": (
                "PS5, CROSSPLAY E COMUNIDADE BRASILEIRA"
                if confirmed_crossplay
                else "PS5 E COMUNIDADE BRASILEIRA"
            ),
            "crossplay_detail": (
                "O servidor tem crossplay ativo entre PlayStation, Xbox e PC. "
                if confirmed_crossplay
                else ""
            ),
            "crossplay_faq_suffix": ", e o servidor tem crossplay" if confirmed_crossplay else "",
        }
        for name, value in crossplay_slots.items():
            if "{" + name + "}" in live_template:
                slots[name] = value
        try:
            rendered = templates.render_description(
                {**profile, "description_template": live_template}, **slots
            )
        except (ValueError, KeyError, AttributeError, TypeError):
            paragraphs.append(seo_paragraph)
        else:
            paragraphs = rendered.strip().split("\n\n")

    if strict_live:
        # Previously verified owner's public invitation (spec 023 D-03).
        # No claim of freshly testing the invite.
        discord = "Discord da comunidade J4CKASS: https://discord.gg/MaEzQTxwMm"
        paragraphs.insert(min(3, len(paragraphs)), _BERTO_LIVE_AUDIENCE)
        paragraphs.insert(min(3, len(paragraphs)), discord)
        if not live_template:
            # Evidence-based historical links and game mechanics make the
            # fallback useful without guessing today's map, mode or result.
            paragraphs.extend(
                [
                    "O que torna Arma Reforger diferente? O trabalho em equipe importa tanto quanto a pontaria: "
                    "reconhecer o terreno, escolher o deslocamento, coordenar pelo rádio e decidir quando recuar. "
                    "Em uma simulação militar, logística, cobertura e comunicação mudam o ritmo de cada partida. "
                    "É gameplay de guerra para quem gosta de estratégia, jogo de tiro tático e cooperação, não só de placar.",
                    "Quem chega pela primeira vez pode acompanhar o raciocínio e perguntar no chat como o jogo funciona. "
                    "Quando a equipe estiver em movimento, observe a comunicação e o terreno; quando houver um objetivo, "
                    "vale discutir alternativas em vez de presumir o desfecho. A live é um lugar para aprender com o jogo, "
                    "conhecer a comunidade brasileira e conversar sem disputar quem sabe mais.",
                    "Quer jogar junto? Converse com o pessoal no Discord e pergunte sobre o servidor, as regras e a "
                    "compatibilidade da sua plataforma. Não precisa chegar sabendo todos os termos do rádio: "
                    "o importante é respeitar os outros jogadores. Se prefere assistir, conta no chat quais aspectos "
                    "de jogos militares te chamam atenção: estratégia, condução de veículos, trabalho de equipe ou realismo.",
                    "Acompanhe o canal para ver as transmissões e replays, os cortes das operações e Shorts. "
                    "Se estiver vendo o replay, deixe o minuto de um trecho que você percebeu e diga por que chamou atenção. "
                    "O comentário tem mais valor quando explica o momento do que quando apenas marca uma cena; "
                    "isso ajuda a conversar sobre o conteúdo sem tirar a experiência do contexto.",
                ]
            )
            past = [
                f"• {row['title']} — https://www.youtube.com/watch?v={row['video_id']}"
                for row in comparison.get("references", [])
            ]
            if past:
                paragraphs.append("TRANSMISSÕES ANTERIORES DO CANAL\n" + "\n".join(past))

    # Reserve the call to action and hashtags before fitting complete editorial paragraphs.
    footer = "\n\n".join(filter(None, (community_call, " ".join(hashtags))))
    remaining = YOUTUBE_DESCRIPTION_LIMIT - len(footer.encode("utf-8")) - 2
    body = _fit_description("\n\n".join(filter(None, paragraphs)), remaining)
    description = "\n\n".join(filter(None, (body, footer)))
    own_videos = pick_own_videos(research.get("own_history") or [], display_game or game)
    channel_for_links = str(research.get("channel_id") or context.get("channel_id") or "")
    if own_videos and channel_for_links and context.get("description_style") != "legacy":
        editorial_terms: list[str] = []
        for raw in ([f"{display_game} {map_name}".strip()] if map_name else []) + [
            _clean_text(t) for t in profile.get("tags_core", []) or []
        ]:
            if (
                raw
                and acceptable(raw)
                and raw.casefold() not in {t.casefold() for t in editorial_terms}
            ):
                if len(", ".join([*editorial_terms, raw])) > 300:
                    break
                editorial_terms.append(raw)
        description = build_editorial_description(
            display_game=display_game,
            platform=platform,
            map_name=map_name,
            campaign=campaign,
            mode=mode,
            server=server,
            hook=hook,
            details=[
                *[_clean_text(d) for d in details if d],
                *([discord, _BERTO_LIVE_AUDIENCE] if strict_live else []),
            ],
            own_videos=own_videos,
            search_terms=editorial_terms,
            hashtags=hashtags,
            channel_id=channel_for_links,
            community_call=community_call,
            limit=YOUTUBE_DESCRIPTION_LIMIT,
            opening_line=custom_opening,
        )

    if strict_live:
        from src.application.services.channel_links import ensure_links_block

        description = ensure_links_block(description, limit=YOUTUBE_DESCRIPTION_LIMIT)

    # Rank keywords in two categories per origins.md lines 93-99:
    # - Factual claim (what happened): strict context requirement
    # - SEO keyword (market research): allowed from research even without context mention
    relevance_tokens = set(context_tokens)

    # Factual claims: only terms that relate to what was actually in the session
    # Research entries carry a `priority`: real competitor tag phrases
    # (`YOUTUBE_REFERENCE_TAGS`) outrank single tokens scraped from titles, which
    # are noisy by construction. Priority sorts before raw mention counts.
    factual_ranked: list[tuple[int, float, str]] = []
    for entry in research.get("keywords", []) or []:
        if not isinstance(entry, dict):
            continue
        term = _clean_text(entry.get("keyword"))
        tokens = set(re.findall(r"[a-zà-ÿ0-9]+", term.casefold()))
        if not term or not acceptable(term) or not tokens or not tokens.issubset(relevance_tokens):
            continue
        overlap = len(tokens.intersection(relevance_tokens))
        try:
            weight = float(entry.get("mention_count") or 1)
        except (TypeError, ValueError):
            weight = 1
        factual_ranked.append((_keyword_priority(entry), weight + overlap * 3, term))

    # SEO keywords: broader market research terms that don't assert facts about content
    # Still require that they share at least one token with known game/platform/context
    seo_ranked: list[tuple[int, float, str]] = []
    for entry in research.get("keywords", []) or []:
        if not isinstance(entry, dict):
            continue
        term = _clean_text(entry.get("keyword"))
        tokens = set(re.findall(r"[a-zà-ÿ0-9]+", term.casefold()))
        if not term or not acceptable(term) or not tokens:
            continue
        # Skip terms already in factual (they're ranked higher)
        if tokens.issubset(relevance_tokens):
            continue
        # SEO keywords must still have SOME relevance to the confirmed context
        # (share at least one token with game/platform/map/server/etc.)
        if not tokens.intersection(relevance_tokens):
            continue
        # SEO keywords from research contribute even without full context mention
        try:
            weight = float(entry.get("mention_count") or 1)
        except (TypeError, ValueError):
            weight = 1
        seo_ranked.append((_keyword_priority(entry), weight, term))

    # Apply vidIQ terms as factual if context-matched, SEO if partially related
    vidiq = research.get("vidiq")
    vidiq_terms_list = (
        _vidiq_terms(research) if isinstance(vidiq, dict) and vidiq.get("used") is True else []
    )
    for term, weight in vidiq_terms_list:
        clean = _clean_text(term)
        tokens = set(re.findall(r"[a-zà-ÿ0-9]+", clean.casefold()))
        if not acceptable(clean):
            continue
        if clean and tokens and tokens.issubset(relevance_tokens):
            factual_ranked.append(
                (2, weight + len(tokens.intersection(relevance_tokens)) * 3, clean)
            )
        elif clean and tokens and tokens.intersection(relevance_tokens):
            # SEO: has some but not full context match
            seo_ranked.append((2, weight, clean))

    factual_ranked.sort(key=lambda row: (-row[0], -row[1], row[2].casefold()))
    seo_ranked.sort(key=lambda row: (-row[0], -row[1], row[2].casefold()))

    # Merge: factual claims first, then SEO keywords
    ranked = factual_ranked + seo_ranked

    # Competitors often tag other games, platforms or DLC. Include a search
    # phrase only when all its words also describe the session or series.
    def words(term: str) -> set[str]:
        return set(re.findall(r"[^\W_]+", term.casefold()))

    blocked = set(profile.get("live_tag_terms_requiring_context", [])) - relevance_tokens
    profile_platforms = {
        _clean_text(profile[key]).casefold()
        for key in ("platform", "platform_search_name")
        if profile.get(key)
    }
    if platform and profile_platforms and platform.casefold() not in profile_platforms:
        blocked.update(words(" ".join(profile_platforms)) - relevance_tokens)

    def configured_tags(field: str) -> list[str]:
        return [
            _clean_text(tag)
            for tag in profile.get(field, [])
            if not blocked.intersection(words(tag))
        ]

    core = configured_tags("tags_core")
    base = configured_tags("tags_base")
    vocabulary = relevance_tokens | words(" ".join([*core, *base, "em no de do com ao vivo"]))
    ranked = [row for row in ranked if words(row[2]) <= vocabulary]
    weak_terms = {
        _clean_text(entry.get("keyword")).casefold()
        for entry in research.get("keywords", []) or []
        if isinstance(entry, dict)
        and entry.get("source") == "YOUTUBE_REFERENCE_TAGS"
        and int(entry.get("channel_count") or 1) < 2
    }
    strong = [term for *_, term in ranked if term.casefold() not in weak_terms]
    weak = [term for *_, term in ranked if term.casefold() in weak_terms]
    map_aliases = (
        [
            _clean_text(alias)
            for alias in (profile.get("map_tag_aliases") or {}).get(map_name.casefold(), [])
        ]
        if map_name
        else []
    )
    # Spec 006: fixed niche tags measured on the market, right after the day's ranked terms.
    market = configured_tags("tags_market")
    # Spec 023 D-05: detailed server name belongs in the description.
    title_terms = _term_core(title=title, terms=(campaign, server))
    confirmed_title_context = [
        term for term in (campaign, server) if term and _fold_terms(term) in title_terms
    ]
    live_facts = (
        (game, platform, map_name, mode, *confirmed_title_context)
        if strict_live
        else (game, platform, map_name, server, mode)
    )
    candidates = [
        *(term for term in live_facts if term),
        *(_BERTO_LIVE_CORE if strict_live else ()),
        *core,
        f"{game} {platform} ao vivo" if game and platform else "",
        *(
            f"{game} {place}"
            for place in ((map_name,) if strict_live else (map_name, server))
            if game and platform and place
        ),
        f"mapa {map_name}" if map_name else "",
        *map_aliases,
        # The title's differentiator is also searched for (RF-02 coherence),
        # unless the owner typed the whole title (then it is not a vetted term).
        # A question hook is copy, not a search term: keep it out of the tag field.
        ""
        if explicit_title or "?" in _title_hook(title, display_game)
        else _title_hook(title, display_game),
        *strong,
        *market,
        *(_BERTO_LIVE_AFFINITY if strict_live else ()),
        *base,
        *_niche_terms(platform),
        *weak,
    ]
    tags: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        tag = _utf8_limit(_clean_text(raw), 100)
        if strict_live:
            tag = tag.casefold()
        if not tag or not acceptable(tag) or tag.casefold() in seen or "\n" in tag or "\r" in tag:
            continue
        if _tag_cost([*tags, tag]) <= YOUTUBE_TAGS_LIMIT:
            tags.append(tag)
            seen.add(tag.casefold())
    term_core = _term_core(
        title=title,
        terms=(
            display_game,
            platform,
            map_name,
            server,
            campaign,
            ""
            if explicit_title or "?" in _title_hook(title, display_game)
            else _title_hook(title, display_game),
        ),
    )
    return {
        "title": title,
        "title_source": title_info["title_source"],
        "title_gate": title_info["title_gate"],
        "title_rejected": title_info.get("title_rejected", []),
        **({"live_title_comparison": comparison} if strict_live else {}),
        "term_core": term_core,
        "term_coverage": _term_coverage(term_core, tags=tags, description=description),
        "description": description,
        "tags": tags,
        "keywords": tags.copy(),
        "tag_rejections": tag_rejections,
        "hashtags": hashtags,
        "opening_call": opening_call,
        "community_call": community_call,
        "promo_text": f"{title}. Acompanhe a live no {load_channel_profile().signature}.",
        "category_id": str(context.get("category_id") or "20"),
        "default_language": language,
        "default_audio_language": audio_language,
    }


async def enrich_daily_research(research: dict, *, game: str, platform: str) -> dict:
    """Explicitly call only currently advertised vidIQ research capabilities.

    Invocation is the caller's explicit-order boundary. No prompt, CLI, or
    collector calls this implicitly; unavailable runtime/capabilities return a
    receipt and leave the baseline evidence usable.
    """
    result = dict(research)
    raw_receipt = research.get("vidiq")
    previous_receipt = raw_receipt if isinstance(raw_receipt, dict) else {}
    receipt: dict[str, Any] = {
        **previous_receipt,
        "status": "UNAVAILABLE",
        "used": bool(previous_receipt.get("used")),
        "game": game,
        "platform": platform,
        "cost_receipts": list(previous_receipt.get("cost_receipts") or []),
    }
    collected = dict(research.get("vidiq_research") or {})
    try:
        from src.infrastructure.secrets import get_secret_provider
        from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
        from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
        from src.infrastructure.vidiq.settings import VidIQSettings
        from src.infrastructure.vidiq.vidiq_video_understanding_provider import extract_balance

        settings = VidIQSettings()
        if not settings.allow_credit_usage:
            receipt.update({"reason": "credit_usage_disabled", "runtime_available": True})
            result["vidiq"] = receipt
            return result
        guard = CreditBudgetGuard(
            CreditPolicy(
                allow_credit_usage=settings.allow_credit_usage,
                max_credits_per_video=settings.max_credits_per_video,
                min_credit_reserve=settings.min_credit_reserve,
            )
        )
        guard.initialize_run()
        client = VidIQMcpClient(settings, get_secret_provider())
        async with client:
            tools = await client.list_tools()
            caps = client.capabilities()
            tool_by_name = {tool.name: tool for tool in tools}
            balance: float | None = None
            balance_tool = caps.resolve("balance")
            if balance_tool:
                try:
                    parsed_balance = await client.call_tool(balance_tool, {})
                    balance = extract_balance(parsed_balance)
                    receipt["balance"] = {
                        "status": "MEASURED" if balance is not None else "UNKNOWN",
                        "value": balance,
                        "observed_at": _iso_now(),
                        "tool": balance_tool,
                    }
                except Exception as exc:
                    receipt["balance"] = {
                        "status": "UNAVAILABLE",
                        "reason": type(exc).__name__,
                        "tool": balance_tool,
                    }
            guard.initialize_run(balance)
            # Preserve the same run's earlier spend when resuming a partially
            # completed opt-in receipt, so a restart cannot reset its budget.
            for old in receipt["cost_receipts"]:
                if old.get("status") not in {"called", "error"}:
                    continue
                charged = old.get("charged")
                if isinstance(charged, (int, float)):
                    guard.restore(str(old.get("tool") or "vidiq_research"), float(charged))
            queries = {
                "keyword_research": f"{game} {platform}",
                "trending_videos": f"{game} {platform}",
                "outliers": f"{game} {platform}",
            }
            for capability, query in queries.items():
                if collected.get(capability, {}).get("status") == "AVAILABLE":
                    continue
                tool_name = caps.resolve(capability)
                if not tool_name:
                    collected[capability] = {
                        "status": "UNAVAILABLE",
                        "reason": "capability_not_advertised",
                    }
                    continue
                tool = tool_by_name.get(tool_name)
                arguments = _vidiq_arguments(
                    tool.input_schema if tool else None, query=query, game=game, platform=platform
                )
                estimated_cost = settings.known_costs.get(
                    tool_name, settings.known_costs.get(capability)
                )
                try:
                    guard.authorize(tool_name, estimated_cost)
                except Exception as exc:
                    collected[capability] = {"status": "UNAVAILABLE", "reason": type(exc).__name__}
                    continue
                try:
                    parsed = await client.call_tool(tool_name, arguments)
                    measured_cost = _measured_vidiq_cost(parsed.data)
                    guard.record(
                        tool_name, measured_cost if measured_cost is not None else estimated_cost
                    )
                    collected[capability] = {
                        "status": "ERROR" if parsed.is_error else "AVAILABLE",
                        "provider": tool_name,
                        "result": parsed.data,
                        "cost": {"value": measured_cost, "basis": "MEASURED"}
                        if measured_cost is not None
                        else {
                            "value": guard.ledger[-1]["charged"],
                            "basis": "CONFIGURED_ESTIMATE"
                            if estimated_cost is not None
                            else "GUARD_ASSUMPTION",
                        },
                    }
                    receipt["cost_receipts"].append(
                        {
                            "capability": capability,
                            "tool": tool_name,
                            "estimated": estimated_cost,
                            "measured": measured_cost,
                            "charged": guard.ledger[-1]["charged"],
                            "basis": "MEASURED"
                            if measured_cost is not None
                            else (
                                "CONFIGURED_ESTIMATE"
                                if estimated_cost is not None
                                else "GUARD_ASSUMPTION"
                            ),
                            "status": "error" if parsed.is_error else "called",
                        }
                    )
                except Exception as exc:
                    # A failed later capability must not discard already
                    # collected evidence or its spend receipt.
                    guard.record(tool_name, estimated_cost)
                    receipt["cost_receipts"].append(
                        {
                            "capability": capability,
                            "tool": tool_name,
                            "estimated": estimated_cost,
                            "measured": None,
                            "charged": guard.ledger[-1]["charged"],
                            "basis": "CONFIGURED_ESTIMATE"
                            if estimated_cost is not None
                            else "GUARD_ASSUMPTION",
                            "status": "error",
                        }
                    )
                    collected[capability] = {
                        "status": "ERROR",
                        "provider": tool_name,
                        "reason": type(exc).__name__,
                    }
            result["vidiq_research"] = collected
            any_available = any(v.get("status") == "AVAILABLE" for v in collected.values())
            receipt.update(
                {
                    "status": "AVAILABLE"
                    if any_available
                    else "PARTIAL"
                    if collected
                    else "UNAVAILABLE",
                    "used": bool(receipt.get("used") or any_available),
                    "runtime_available": True,
                    "advertised_tools": len(tools),
                    "remaining_run_budget_estimate": max(
                        0.0, settings.max_credits_per_video - guard.spent
                    ),
                }
            )
    except Exception as exc:
        receipt.update(
            {
                "status": "PARTIAL" if collected else "UNAVAILABLE",
                "reason": type(exc).__name__,
                "runtime_available": False,
            }
        )
    result["vidiq_research"] = collected
    result["vidiq"] = receipt
    return result


def _vidiq_arguments(
    schema: dict | None, *, query: str, game: str, platform: str
) -> dict[str, Any]:
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    required = schema.get("required", []) if isinstance(schema, dict) else []
    if not isinstance(properties, dict):
        properties = {}
    arguments: dict[str, Any] = {}
    for name, definition in properties.items():
        key = str(name).casefold()
        if key in {"query", "keyword", "search_term", "topic", "keywords"}:
            arguments[name] = query
        elif key in {"region", "region_code", "country", "country_code", "market"}:
            enum = definition.get("enum") if isinstance(definition, dict) else None
            arguments[name] = "BR" if not enum or "BR" in enum else enum[0]
        elif key in {"language", "relevance_language", "lang"}:
            enum = definition.get("enum") if isinstance(definition, dict) else None
            arguments[name] = "pt-BR" if enum and "pt-BR" in enum else "pt"
        elif key in {"game", "game_name"}:
            arguments[name] = game
        elif key in {"platform", "device"}:
            arguments[name] = platform
        elif key in required and isinstance(definition, dict) and "default" in definition:
            arguments[name] = definition["default"]
    if not properties:
        arguments = {"query": query, "region": "BR"}
    return arguments


def _measured_vidiq_cost(payload: Any) -> float | None:
    if isinstance(payload, dict):
        for key in ("credits_used", "credit_cost", "creditsUsed", "cost_credits"):
            value = payload.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        for value in payload.values():
            measured = _measured_vidiq_cost(value)
            if measured is not None:
                return measured
    elif isinstance(payload, list):
        for item in payload:
            measured = _measured_vidiq_cost(item)
            if measured is not None:
                return measured
    return None


def summarize_daily_research(research: dict) -> dict:
    """Return compact evidence and failures without copying raw reference dumps."""

    def ref_summary(ref: Any) -> dict[str, Any]:
        if not isinstance(ref, dict):
            return {}
        summary = {
            key: ref.get(key)
            for key in (
                "channel_id",
                "channel_title",
                "market",
                "search_cohort",
                "search_region",
                "search_language",
                "channel_country",
                "channel_country_status",
                "channel_country_evidence",
                "declared_video_language",
                "declared_video_language_status",
                "published_at",
                "title",
                "url",
                "video_id",
                "format_evidence",
                "live_broadcast_content",
                "live_actual_start",
                "live_actual_end",
                "relevance_basis",
                "keywords",
                "tags",
                "thumbnail",
                "thumbnails",
            )
            if ref.get(key) is not None
        }
        metrics = ref.get("metrics")
        if isinstance(metrics, dict):
            summary["metrics"] = {
                key: metrics.get(key)
                for key in ("status", "views", "likes", "comments", "duration_seconds")
                if metrics.get(key) is not None
            }
        return summary

    analytics = research.get("youtube_analytics")
    if not isinstance(analytics, dict) or not analytics:
        analytics = research.get("analytics", {})
    analytics_summary = {
        key: analytics.get(key)
        for key in ("status", "provider", "reason", "window_days", "fetched_at")
        if analytics.get(key) is not None
    }
    metric_rows = analytics.get("recent_videos") or analytics.get("recent_video_metrics")
    if isinstance(metric_rows, list):
        # Rows arrive straight from the Analytics API in camelCase; accept both
        # spellings so retention reaches the report instead of silently
        # collapsing it to the single key whose name happened to match.
        aliases = {
            "video_id": ("video_id", "video"),
            "views": ("views",),
            "watch_time_minutes": ("watch_time_minutes", "estimatedMinutesWatched"),
            "average_view_duration_seconds": (
                "average_view_duration_seconds",
                "averageViewDuration",
            ),
            "average_view_percentage": (
                "average_view_percentage",
                "averageViewPercentage",
            ),
        }
        analytics_summary["recent_video_metrics"] = [
            {
                key: next(
                    (row[name] for name in names if row.get(name) is not None),
                    None,
                )
                for key, names in aliases.items()
                if any(row.get(name) is not None for name in names)
            }
            for row in metric_rows
            if isinstance(row, dict)
        ]
    return {
        "channel_id": research.get("channel_id"),
        "game": research.get("game"),
        "platform": research.get("platform"),
        "generated_at": research.get("generated_at"),
        "complete": bool(research.get("complete")),
        "checkpointable": bool(research.get("checkpointable")),
        "counts": research.get("counts", {}),
        "format_comparisons": research.get("format_comparisons", {}),
        "own_format_comparisons": research.get("own_format_comparisons", {}),
        "visual_benchmarks": research.get("visual_benchmarks", {}),
        "brazilian_references": [
            ref_summary(r) for r in research.get("brazilian_references", []) if isinstance(r, dict)
        ],
        "international_references": [
            ref_summary(r)
            for r in research.get("international_references", [])
            if isinstance(r, dict)
        ],
        "own_metrics": research.get("own_metrics", []),
        "own_history_rejections": [
            {
                key: row[key]
                for key in ("video_id", "reason", "actual_channel_id", "observed_at")
                if key in row
            }
            for row in research.get("own_history_rejections", [])
            if isinstance(row, dict) and row.get("reason") == "VIDEOS_LIST_CHANNEL_MISMATCH"
        ],
        "own_history": [
            {
                key: row.get(key)
                for key in (
                    "video_id",
                    "channel_id",
                    "title",
                    "privacy_status",
                    "published_at",
                    "duration_seconds",
                    "views",
                    "likes",
                    "format_evidence",
                    "live_broadcast_content",
                    "live_actual_start",
                    "live_actual_end",
                    "tags",
                    "thumbnails",
                )
                if row.get(key) is not None
            }
            for row in research.get("own_history", [])
            if isinstance(row, dict)
        ],
        "analytics": analytics_summary,
        "research_date": research.get("research_date"),
        "research_scope": research.get("research_scope"),
        "historical_checkpoint": research.get("historical_checkpoint"),
        "keywords": research.get("keywords", [])[:15],
        "market_advisory": research.get("market_advisory", {"status": "NOT_CONFIGURED"}),
        "live_packaging_advisory": research.get(
            "live_packaging_advisory", {"status": "NOT_CONFIGURED"}
        ),
        "provenance": research.get("provenance", []),
        "partial_failures": research.get("partial_failures", []),
        "vidiq_research": {
            capability: {
                "status": section.get("status"),
                "provider": section.get("provider"),
                "reason": section.get("reason"),
                **(
                    {
                        "keywords": [
                            term
                            for term, _ in _vidiq_terms({"vidiq_research": {capability: section}})[
                                :20
                            ]
                        ]
                    }
                    if capability == "keyword_research"
                    else {}
                ),
            }
            for capability, section in (research.get("vidiq_research") or {}).items()
            if isinstance(section, dict)
        },
        "vidiq": research.get("vidiq", {"status": "NOT_REQUESTED", "used": False}),
    }
