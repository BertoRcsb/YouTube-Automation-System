"""Coletor de outliers por canal (spec 018, T1).

Lê canais e vídeos recentes pela YouTube Data API (service injetado) e pontua
quanto cada vídeo passou da mediana do próprio canal, no mesmo formato.

Regra de ausência: dado faltando nunca vira 0. Views ausente fica None e fica
fora da mediana.
"""

from __future__ import annotations

import asyncio
import re
import statistics
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

SHORT_MAX_SECONDS = 180
MIN_AGE_DAYS = 3
MIN_SAMPLE = 5
OUTLIER_RATIO = 2.0
BATCH_SIZE = 50
CHANNEL_PART = "snippet,statistics,contentDetails"
VIDEO_PART = "snippet,statistics,contentDetails,liveStreamingDetails"
_THUMBNAIL_ORDER = ("maxres", "standard", "high", "medium", "default")
_DURATION_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def parse_duration(value: str | None) -> int | None:
    """Converte duração ISO 8601 (ex.: 'PT1H2M3S') em segundos. Vazio ou inválido vira None."""
    if not value or not isinstance(value, str):
        return None
    match = _DURATION_RE.match(value.strip().upper())
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(group) if group else 0 for group in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _coerce_datetime(value: Any) -> datetime | None:
    """Aceita datetime ou string ISO; devolve datetime timezone-aware em UTC."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _thumbnail_url(snippet: dict[str, Any]) -> str | None:
    thumbnails = snippet.get("thumbnails") or {}
    for key in _THUMBNAIL_ORDER:
        url = (thumbnails.get(key) or {}).get("url")
        if url:
            return str(url)
    return None


def _chunks(items: Sequence[str], size: int) -> Iterator[list[str]]:
    for offset in range(0, len(items), size):
        yield list(items[offset : offset + size])


def _unique(values: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def _video_format(duration_seconds: int | None, live_start: Any) -> str:
    if live_start:
        return "live"
    if duration_seconds is not None and duration_seconds <= SHORT_MAX_SECONDS:
        return "short"
    return "long"


def _video_record(item: dict[str, Any]) -> dict[str, Any]:
    snippet = item.get("snippet") or {}
    statistics_ = item.get("statistics") or {}
    content = item.get("contentDetails") or {}
    live = item.get("liveStreamingDetails") or {}
    duration_seconds = parse_duration(content.get("duration"))
    tags = snippet.get("tags")
    return {
        "video_id": str(item.get("id") or ""),
        "channel_id": snippet.get("channelId"),
        "channel_title": snippet.get("channelTitle"),
        "title": snippet.get("title") or "",
        "published_at": _coerce_datetime(snippet.get("publishedAt")),
        "views": _to_int(statistics_.get("viewCount")),
        "likes": _to_int(statistics_.get("likeCount")),
        "comments": _to_int(statistics_.get("commentCount")),
        "duration_seconds": duration_seconds,
        "format": _video_format(duration_seconds, live.get("actualStartTime")),
        "tags": list(tags) if isinstance(tags, list) else None,
        "thumbnail_url": _thumbnail_url(snippet),
        "default_audio_language": snippet.get("defaultAudioLanguage"),
    }


async def fetch_channels(service: Any, ids: Sequence[str]) -> list[dict[str, Any]]:
    """Busca canais por id, em lotes de 50. Devolve os itens crus da API."""
    unique = _unique([str(identifier).strip() for identifier in ids if str(identifier).strip()])
    items: list[dict[str, Any]] = []
    for batch in _chunks(unique, BATCH_SIZE):
        request = service.channels().list(part=CHANNEL_PART, id=",".join(batch))
        response = await asyncio.to_thread(request.execute)
        items.extend(item for item in response.get("items", []) if isinstance(item, dict))
    return items


async def fetch_recent_videos(
    service: Any, uploads_playlist_id: str, limit: int = 50
) -> list[dict[str, Any]]:
    """Lista os vídeos recentes da playlist de uploads, com detalhes, na ordem da playlist."""
    if limit <= 0 or not uploads_playlist_id:
        return []
    video_ids: list[str] = []
    page_token: str | None = None
    while len(video_ids) < limit:
        kwargs: dict[str, Any] = {
            "part": "contentDetails",
            "playlistId": uploads_playlist_id,
            "maxResults": min(BATCH_SIZE, limit - len(video_ids)),
        }
        if page_token:
            kwargs["pageToken"] = page_token
        request = service.playlistItems().list(**kwargs)
        response = await asyncio.to_thread(request.execute)
        for item in response.get("items", []):
            video_id = (item.get("contentDetails") or {}).get("videoId")
            if video_id and video_id not in video_ids:
                video_ids.append(str(video_id))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    video_ids = video_ids[:limit]

    records: dict[str, dict[str, Any]] = {}
    for batch in _chunks(video_ids, BATCH_SIZE):
        request = service.videos().list(part=VIDEO_PART, id=",".join(batch))
        response = await asyncio.to_thread(request.execute)
        for item in response.get("items", []):
            if isinstance(item, dict) and item.get("id"):
                record = _video_record(item)
                records[record["video_id"]] = record
    return [records[video_id] for video_id in video_ids if video_id in records]


def outlier_scores(videos: Sequence[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Pontua cada vídeo contra a mediana do seu canal e formato.

    Só entram na amostra vídeos com pelo menos MIN_AGE_DAYS de idade e views
    conhecidas. ratio é None quando a amostra tem menos de MIN_SAMPLE vídeos,
    quando a mediana é 0 ou quando o próprio vídeo não tem amostra válida.
    Não altera a lista recebida.
    """
    now_utc = _coerce_datetime(now)
    if now_utc is None:
        raise ValueError("now precisa ser um datetime")
    scored = [dict(video) for video in videos]
    groups: dict[tuple[Any, Any], list[dict[str, Any]]] = {}

    for video in scored:
        published = _coerce_datetime(video.get("published_at"))
        age_days = (
            None if published is None else int((now_utc - published).total_seconds() // 86400)
        )
        video["age_days"] = age_days
        video["channel_median"] = None
        video["ratio"] = None
        video["outlier"] = False
        if age_days is None or age_days < MIN_AGE_DAYS or video.get("views") is None:
            continue
        groups.setdefault((video.get("channel_id"), video.get("format")), []).append(video)

    for members in groups.values():
        views = [member["views"] for member in members]
        median = statistics.median(views)
        for member in members:
            member["channel_median"] = median
            if len(views) < MIN_SAMPLE or median == 0:
                continue
            ratio = member["views"] / median
            member["ratio"] = ratio
            member["outlier"] = ratio >= OUTLIER_RATIO
    return scored


async def discover_channels(service: Any, queries: Sequence[dict[str, Any]]) -> list[str]:
    """Pesquisa vídeos por consulta (ordem de views) e devolve os channel ids únicos, na ordem."""
    channel_ids: list[str] = []
    for query in queries:
        kwargs: dict[str, Any] = {
            "part": "snippet",
            "type": "video",
            "order": "viewCount",
            "maxResults": 50,
        }
        for key in ("q", "regionCode", "relevanceLanguage"):
            value = query.get(key)
            if value:
                kwargs[key] = value
        request = service.search().list(**kwargs)
        response = await asyncio.to_thread(request.execute)
        for item in response.get("items", []):
            channel_id = (item.get("snippet") or {}).get("channelId")
            if channel_id and channel_id not in channel_ids:
                channel_ids.append(str(channel_id))
    return channel_ids
