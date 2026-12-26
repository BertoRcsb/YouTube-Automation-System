"""CLI for re-processing an already-published VOD: re-download it, refresh
SEO and the thumbnail.

`vod fetch` only downloads a local copy via yt-dlp. `vod prepare` only reads
from YouTube (get_video_details) and writes a local changeset file. Neither
command ever writes to YouTube -- that happens later via the existing
top-level `approve`/`publish` commands.

Chapters/transcript extraction is intentionally out of scope for this phase
(would require wiring a Whisper transcription step) -- `vod prepare` still
produces a complete, valuable title/description/tags/thumbnail proposal
without it. This is a documented scope decision, not an oversight.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import click
import structlog

logger = structlog.get_logger(__name__)


async def _build_youtube_client_async():
    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    return YouTubeClient(credentials)


def _build_youtube_client():
    return asyncio.run(_build_youtube_client_async())


def _storage_root() -> Path:
    return Path(os.getenv("STORAGE_PATH", "./storage"))


def _vod_dir(video_id: str) -> Path:
    return _storage_root() / "incoming" / "vod" / video_id


@click.group(name="vod")
def vod_group() -> None:
    """Re-process an already-published VOD: re-download it, refresh SEO/thumbnail."""


@vod_group.command(name="fetch")
@click.argument("video_id")
@click.option("--max-height", type=int, default=None)
def vod_fetch_cmd(video_id: str, max_height: int | None) -> None:
    """Download a local copy of an already-published video via yt-dlp."""
    from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader

    out_dir = _vod_dir(video_id)
    downloader = YtDlpDownloader()
    path = downloader.download(video_id, out_dir, max_height=max_height)

    manifest = {
        "video_id": video_id,
        "downloaded_at": datetime.now(UTC).isoformat(),
        "max_height": max_height,
        "path": str(path),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    click.echo(str(path))


@vod_group.command(name="prepare")
@click.argument("video_id")
@click.option("--game", default=None)
@click.option("--thumbnail/--no-thumbnail", default=True)
def vod_prepare_cmd(video_id: str, game: str | None, thumbnail: bool) -> None:
    """Propose refreshed SEO metadata (+ optional thumbnail) for an
    already-downloaded VOD. Never writes to YouTube -- only proposes a local
    changeset. Run `vod fetch VIDEO_ID` first.
    """
    source_path = _vod_dir(video_id) / "source.mp4"
    if not source_path.exists():
        raise click.ClickException(
            f"No local source found at {source_path}. Run `vod fetch {video_id}` first."
        )

    async def _run() -> None:
        from src.application.services import optimization_flow
        from src.application.services.series_templates import SeriesTemplates

        yt = await _build_youtube_client_async()
        video = await yt.get_video_details(video_id)
        snapshot = optimization_flow.write_snapshot(video_id, video)

        proposal = await optimization_flow.build_optimization_proposal(video)

        templates = SeriesTemplates.load()
        guess = game or video.get("title") or video.get("description")
        entry = templates.match(guess)

        if entry:
            title_after = templates.render_title(entry, hook=video.get("title", ""))
            description_after = templates.render_description(
                entry,
                payoff=video.get("description", ""),
                cta=entry.get("comment_cta", ""),
                hashtags=" ".join(entry.get("hashtags", [])),
            )
            proposal["title_after"] = title_after
            proposal["description_after"] = description_after
            proposal["tags_after"] = entry.get("tags_base", []) or proposal["tags_after"]

        # NOTE: chapter/transcript extraction is a future enhancement -- see
        # module docstring. This command intentionally skips wiring Whisper
        # here and still produces a complete title/description/tags/
        # thumbnail proposal.

        selected_path: str | None = None
        if thumbnail:
            selected_path = await _maybe_build_vod_thumbnail(
                video_id, source_path, proposal["title_after"], game, entry
            )

        distribution = None
        if entry and entry.get("playlist_title"):
            distribution = {"playlist_title": entry["playlist_title"]}

        changeset = optimization_flow.write_changeset(
            video_id,
            video,
            proposal,
            snapshot,
            kind="vod",
            thumbnail_path=selected_path,
            distribution=distribution,
        )

        click.echo("VOD Prepare Proposal")
        click.echo("=" * 50)
        click.echo(f"TITLE BEFORE: {proposal['title_before']}")
        click.echo(f"TITLE AFTER:  {proposal['title_after']}")
        click.echo(f"DESCRIPTION BEFORE: {proposal['description_before'][:120]}")
        click.echo(f"DESCRIPTION AFTER:  {proposal['description_after'][:120]}")
        click.echo(f"TAGS BEFORE: {proposal['tags_before']}")
        click.echo(f"TAGS AFTER:  {proposal['tags_after']}")
        if selected_path:
            click.echo(f"THUMBNAIL: {selected_path}")
        click.echo(f"Changeset: {changeset['changeset_id']}")
        click.echo()
        click.echo(
            f"Run: python -m src.interfaces.cli.main approve {video_id} && "
            f"python -m src.interfaces.cli.main publish {video_id}"
        )

    asyncio.run(_run())


async def _maybe_build_vod_thumbnail(
    video_id: str, source_path: Path, title: str, game: str | None, series_entry: dict | None
) -> str | None:
    from src.application.services.thumbnail_studio import (
        StudioOptions,
        StudioRequest,
        ThumbnailStudio,
    )
    from src.infrastructure.secrets import get_secret_provider

    output_dir = str(_storage_root() / "thumbnails_generated" / f"vod_{video_id}")
    request = StudioRequest(
        run_id=f"vod_{video_id}",
        output_dir=output_dir,
        title=title,
        game=game,
        identity={},
        key_moments=[],
        duration=None,
        video_path=str(source_path),
        rendered_path=None,
        source_probe={},
        brief=None,
        research_payload={},
        concepts=[],
        series_template=series_entry,
        options=StudioOptions.from_env(),
    )
    try:
        studio = ThumbnailStudio.from_env(get_secret_provider())
        result = await studio.run(request)
        return result.selected_path
    except Exception as exc:
        logger.warning("vod_prepare_thumbnail_failed", error=str(exc)[:200])
        click.echo(f"WARNING: thumbnail generation failed ({exc}); continuing without a thumbnail.")
        return None


@vod_group.command(name="status")
@click.argument("video_id")
def vod_status_cmd(video_id: str) -> None:
    """Print whatever changeset state currently exists for VIDEO_ID."""
    from src.application.services import optimization_flow

    for state in ("READY_FOR_REVIEW", "APPROVED", "APPLYING", "APPLIED", "VERIFIED"):
        try:
            path, changeset = optimization_flow.load_latest_changeset(video_id, state)
            click.echo(f"state: {state}")
            click.echo(f"changeset: {changeset.get('changeset_id')} ({path})")
            return
        except FileNotFoundError:
            continue
    click.echo("no changeset found")


def register(cli) -> None:
    cli.add_command(vod_group)
