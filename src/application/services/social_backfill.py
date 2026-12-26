"""Second social flow: repost the channel's best already-public Shorts as Reels (spec 010).

Everything here is local or read-only toward the platforms: it ranks the owner's own
public Shorts by Analytics views, downloads them once and records the file hash. The
registry is deliberately NOT part of the normal inventory, so the automatic
``publicar nas redes`` scheduler can never post a batch Short with its automatic caption.
Publishing goes through ``SocialPublication`` with the explicit ``publicar lote nas redes``
order.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from src.application.services.daily_session_store import VIDEO_ID, read_json, write_json
from src.application.services.shorts_visual_evidence import sha256_file
from src.infrastructure.youtube.youtube_client import YouTubeApiError

MAX_SHORT_SECONDS = 180
POOL_FACTOR = 5
MIN_POOL = 50
BACKFILL_SESSION = "backfill"


class BackfillError(RuntimeError):
    """A Short could not be ranked, downloaded or validated for the batch."""


def backfill_dir(storage: Path) -> Path:
    return storage / "social_shorts" / "backfill"


def registry_path(storage: Path) -> Path:
    return backfill_dir(storage) / "registry.json"


def load_registry(storage: Path) -> dict:
    path = registry_path(storage)
    return read_json(path) if path.is_file() else {"items": {}}


def known_video_ids(storage: Path) -> set[str]:
    """Videos already queued or published in the social flow (any network)."""
    state_path = storage / "social_shorts" / "state.json"
    if not state_path.is_file():
        return set()
    return {item["video_id"] for item in read_json(state_path).get("items", {}).values()}


async def rank_candidates(
    analytics,
    youtube,
    *,
    channel_id: str,
    game: str,
    matcher: Callable[[str], dict | None],
    limit: int,
    exclude: set[str],
    today: date | None = None,
    lookback_days: int = 365,
) -> list[dict]:
    """Best public Shorts of the owner's channel for ``game``, ordered by views.

    A video is kept only when YouTube confirms it belongs to ``channel_id``, is public,
    lasts at most three minutes and its title/tags identify ``game``. Videos in
    ``exclude`` (already in the social flow) are skipped.
    """
    today = today or datetime.now(UTC).date()
    pool = min(max(limit * POOL_FACTOR, MIN_POOL), 200)
    ranked = await analytics.get_top_shorts(
        today - timedelta(days=lookback_days), today, max_results=pool
    )
    result: list[dict] = []
    for row in ranked:
        if len(result) >= limit:
            break
        video_id = row.get("video")
        if not VIDEO_ID.fullmatch(video_id or "") or video_id in exclude:
            continue
        try:
            details = await youtube.get_video_details(video_id)
        except YouTubeApiError as exc:
            if str(exc) == "Video not found":
                continue
            raise
        duration = details.get("duration_seconds")
        if (
            details.get("channel_id") != channel_id
            or details.get("privacy_status") != "public"
            or not details.get("published_at")
            or not duration
            or duration > MAX_SHORT_SECONDS
        ):
            continue
        text = f"{details.get('title') or ''} {' '.join(details.get('tags') or [])}"
        matched = matcher(text)
        if (matched or {}).get("display_name") != game:
            continue
        result.append(
            {
                "video_id": video_id,
                "views": row.get("views"),
                "average_view_percentage": row.get("averageViewPercentage"),
                "title": details.get("title"),
                "published_at": details["published_at"],
                "duration": duration,
            }
        )
    return result


def _probe(path: Path):
    from src.infrastructure.video.ffprobe import FFProbeWrapper

    return FFProbeWrapper.probe_video(str(path))


def download_short(
    video: dict,
    storage: Path,
    *,
    downloader=None,
    probe: Callable[[Path], object] = _probe,
) -> dict:
    """Download one own public Short into the batch folder and validate it.

    The channel owner was proven by ``rank_candidates`` (``channel_id`` from the API)
    before this runs; here the file must be a vertical 9:16 MP4 with audio.
    """
    video_id = video["video_id"]
    if not VIDEO_ID.fullmatch(video_id):
        raise BackfillError("ID de vídeo inválido.")
    target = backfill_dir(storage) / f"{video_id}.mp4"
    if not (target.is_file() and _valid(target, probe)):
        if downloader is None:
            from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader

            downloader = YtDlpDownloader()
        from src.infrastructure.video.ytdlp_downloader import YtDlpError

        try:
            downloader.download_vod(video_id, target, min_height=1080)
        except YtDlpError as exc:
            raise BackfillError(f"Falha no download de {video_id}: {str(exc)[-300:]}") from exc
        if not _valid(target, probe):
            target.unlink(missing_ok=True)
            raise BackfillError(
                f"{video_id}: o arquivo baixado não é um MP4 9:16 nativo de pelo menos 1080×1920 com áudio."
            )
    return {
        **video,
        "asset": str(target),
        "asset_sha256": sha256_file(target),
        "downloaded_at": datetime.now(UTC).isoformat(),
    }


def _valid(path: Path, probe: Callable[[Path], object]) -> bool:
    try:
        meta = probe(path)
    except Exception:
        return False
    return bool(
        getattr(meta, "has_audio", False)
        and getattr(meta, "duration_seconds", 0) > 0
        and getattr(meta, "width", 0) >= 1080
        and getattr(meta, "height", 0) >= 1920
        and getattr(meta, "width", 0) * 16 == getattr(meta, "height", 0) * 9
    )


def prepare_batch(
    ranked: list[dict],
    storage: Path,
    *,
    downloader=None,
    probe: Callable[[Path], object] = _probe,
) -> dict:
    """Download every ranked Short; a failure skips that video and never stops the rest."""
    registry = load_registry(storage)
    failed: dict[str, str] = {}
    for video in ranked:
        try:
            registry["items"][video["video_id"]] = download_short(
                video, storage, downloader=downloader, probe=probe
            )
        except Exception as exc:  # one bad download never stops the batch
            failed[video["video_id"]] = str(exc)[-300:]
    write_json(registry_path(storage), registry)
    return {"registry": registry, "failed": failed}


def registry_sources(storage: Path) -> Iterator[tuple]:
    """Registry rows in the tuple shape ``social_inventory.inventory`` expects."""
    for video_id, row in load_registry(storage).get("items", {}).items():
        yield (
            video_id,
            row.get("asset"),
            row.get("asset_sha256"),
            BACKFILL_SESSION,
            f"backfill-{video_id}",
        )


def draft_review(rows: list[dict], policy: dict) -> dict:
    """Review skeleton for the editorial pass. Nothing publishes from it as is.

    ``audio_authorized`` starts False and captions are empty: the reviewer fills them
    after watching each clip. A clip longer than the direct-upload limit already carries
    ``start_seconds``/``end_seconds`` to be narrowed to a window within the limit.
    """
    limit = policy["instagram_max_seconds"]
    items = []
    for row in rows:
        variant: dict = {"caption": "", "cover_ms": 1000}
        if row["duration"] > limit:
            variant.update(start_seconds=0, end_seconds=limit)
        items.append(
            {
                "video_id": row["video_id"],
                "title": row.get("title"),
                "views": row.get("views"),
                "duration": row["duration"],
                "reviewed_sha256": row["asset_sha256"],
                "audio_authorized": False,
                "scene": "",
                "reason": "",
                "instagram": variant,
            }
        )
    return {"items": items}
