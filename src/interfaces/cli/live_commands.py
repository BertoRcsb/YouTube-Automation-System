"""CLI for optimizing a currently-live or recently-ended YouTube broadcast.

No command in this file performs a remote YouTube write. `live prepare` only
reads from YouTube (get_video_details/list_live_broadcasts) and writes a
local changeset file; `live detect`/`live apply` never touch the network for
writes either. Approving/publishing the proposed changeset is done via the
existing top-level `approve`/`publish` CLI commands, matching this repo's
"no remote write without explicit human approval" convention.
"""

from __future__ import annotations

import asyncio

import click
import structlog

logger = structlog.get_logger(__name__)


async def _build_youtube_client_async():
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.infrastructure.secrets import get_secret_provider

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    return YouTubeClient(credentials)


def _build_youtube_client():
    return asyncio.run(_build_youtube_client_async())


@click.group(name="live")
def live_group() -> None:
    """Optimize a currently-live or recently-ended YouTube broadcast."""


@live_group.command(name="detect")
@click.option("--status", "broadcast_status", type=click.Choice(["active", "upcoming", "completed"]), default="active")
def live_detect_cmd(broadcast_status: str) -> None:
    """List the authenticated user's live broadcasts matching --status."""

    async def _run():
        yt = await _build_youtube_client_async()
        return await yt.list_live_broadcasts(broadcast_status=broadcast_status)

    broadcasts = asyncio.run(_run())
    if not broadcasts:
        click.echo(f"No broadcasts found with status={broadcast_status}")
        return

    rows = [("broadcast_id", "title", "life_cycle_status", "privacy_status", "scheduled_start", "actual_start")]
    for b in broadcasts:
        rows.append(
            (
                str(b.get("broadcast_id")),
                str(b.get("title")),
                str(b.get("life_cycle_status")),
                str(b.get("privacy_status")),
                str(b.get("scheduled_start")),
                str(b.get("actual_start")),
            )
        )
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        click.echo("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)))


def _live_template_entry(entry: dict) -> dict:
    """Return a copy of `entry` with `title_patterns` and `description_template`
    swapped for their live-specific variants (if present), so `SeriesTemplates`
    functions render the LIVE title and description without needing to change
    their signatures.
    """
    live_patterns = entry.get("live_title_patterns")
    live_description = entry.get("live_description_template")
    if not live_patterns and not live_description:
        return entry
    copy = dict(entry)
    if live_patterns:
        copy["title_patterns"] = live_patterns
    if live_description:
        copy["description_template"] = live_description
    return copy


async def _score_title_optionally(title: str, description: str) -> dict | None:
    try:
        from src.application.services.title_scorer import TitleScorer

        return TitleScorer().score_title_candidate(title, narrative=description)
    except Exception as exc:
        logger.warning("live_prepare_title_score_failed", error=str(exc)[:200])
        return None


@live_group.command(name="prepare")
@click.option("--active", is_flag=True, default=False)
@click.option("--broadcast-id", default=None)
@click.option("--game", required=True)
@click.option("--hook", default=None, help="Short phrase for the title template's {hook} slot.")
@click.option("--server", default=None, help="Server name for the title/description template's {server} slot.")
@click.option("--thumbnail/--no-thumbnail", default=True)
@click.option("--reference-frames", default=None, help="Directory of frame images for the thumbnail studio (live mode has no local video).")
@click.option("--providers", default=None)
def live_prepare_cmd(
    active: bool,
    broadcast_id: str | None,
    game: str,
    hook: str | None,
    server: str | None,
    thumbnail: bool,
    reference_frames: str | None,
    providers: str | None,
) -> None:
    """Propose SEO metadata (+ optional thumbnail) for a live/recently-live
    broadcast. Never writes to YouTube -- only proposes a local changeset.
    """
    if bool(active) == bool(broadcast_id):
        raise click.ClickException("Pass exactly one of --active or --broadcast-id")

    async def _run() -> None:
        from src.application.services import optimization_flow
        from src.application.services.series_templates import SeriesTemplates

        yt = await _build_youtube_client_async()

        target_id = broadcast_id
        if active:
            broadcasts = await yt.list_live_broadcasts(broadcast_status="active")
            if not broadcasts:
                raise click.ClickException("No active broadcasts found")
            target_id = broadcasts[0]["broadcast_id"]

        video = await yt.get_video_details(target_id)
        snapshot = optimization_flow.write_snapshot(target_id, video)

        templates = SeriesTemplates.load()
        entry = templates.match(game)

        if entry:
            live_entry = _live_template_entry(entry)
            title_after = templates.render_title(live_entry, hook=hook or "", server=server or "")
            # `context` is left empty on purpose: the live description
            # template already hardcodes the real server name/mode (see
            # config/knowledge/series_templates.yaml live_description_template),
            # so repeating it here via `server` would just duplicate the
            # "Servidor:" line in the rendered description.
            description_after = templates.render_description(
                live_entry,
                payoff=hook or "",
                context="",
                cta=entry.get("comment_cta", ""),
                hashtags=" ".join(entry.get("hashtags", [])),
            )
            tags_after = entry.get("tags_base", []) or video.get("tags", [])
        else:
            title_after = video["title"]
            description_after = video.get("description") or ""
            tags_after = video.get("tags") or []

        score = await _score_title_optionally(title_after, description_after)
        if score:
            click.echo(f"Title score: {score.get('TITLE_SCORE')}")

        selected_path: str | None = None
        if thumbnail:
            selected_path = await _maybe_build_live_thumbnail(
                target_id, title_after, game, reference_frames, providers, entry
            )

        proposal = {
            "title_before": video["title"],
            "title_after": title_after,
            "description_before": video.get("description", ""),
            "description_after": description_after,
            "tags_before": video.get("tags", []),
            "tags_after": tags_after,
        }

        distribution = None
        if entry and entry.get("comment_cta"):
            distribution = {"comment_text": entry["comment_cta"]}

        changeset = optimization_flow.write_changeset(
            target_id,
            video,
            proposal,
            snapshot,
            kind="live",
            thumbnail_path=selected_path,
            distribution=distribution,
        )

        click.echo("Live Prepare Proposal")
        click.echo("=" * 50)
        click.echo(f"TITLE BEFORE: {video['title']}")
        click.echo(f"TITLE AFTER:  {title_after}")
        click.echo(f"DESCRIPTION BEFORE: {(video.get('description') or '')[:120]}")
        click.echo(f"DESCRIPTION AFTER:  {description_after[:120]}")
        click.echo(f"TAGS BEFORE: {video.get('tags', [])}")
        click.echo(f"TAGS AFTER:  {tags_after}")
        if selected_path:
            click.echo(f"THUMBNAIL: {selected_path}")
        click.echo(f"Changeset: {changeset['changeset_id']}")
        click.echo()
        click.echo(
            f"Run: python -m src.interfaces.cli.main approve {target_id} && "
            f"python -m src.interfaces.cli.main live apply --broadcast-id {target_id} --yes"
        )

    asyncio.run(_run())


async def _maybe_build_live_thumbnail(
    video_id: str,
    title: str,
    game: str | None,
    reference_frames_dir: str | None,
    providers: str | None,
    series_entry: dict | None,
) -> str | None:
    from pathlib import Path

    from src.application.services.thumbnail_studio import StudioOptions, StudioRequest, ThumbnailStudio

    frames: tuple[str, ...] = ()
    if reference_frames_dir:
        ref_dir = Path(reference_frames_dir)
        if ref_dir.exists():
            frames = tuple(
                str(p) for p in sorted(ref_dir.iterdir()) if p.suffix.lower() in (".jpg", ".jpeg", ".png")
            )

    options = StudioOptions.from_env()
    if providers is not None:
        options.image_providers = tuple(p.strip() for p in providers.split(",") if p.strip())

    import os

    from src.infrastructure.secrets import get_secret_provider

    output_dir = str(Path(os.getenv("STORAGE_PATH", "./storage")) / "thumbnails_generated" / f"live_{video_id}")
    request = StudioRequest(
        run_id=f"live_{video_id}",
        output_dir=output_dir,
        title=title,
        game=game,
        identity={},
        key_moments=[],
        duration=None,
        video_path=None,
        rendered_path=None,
        source_probe={},
        brief=None,
        research_payload={},
        concepts=[],
        series_template=series_entry,
        reference_frames=frames,
        options=options,
    )

    try:
        studio = ThumbnailStudio.from_env(get_secret_provider())
        result = await studio.run(request)
        return result.selected_path
    except RuntimeError as exc:
        if "THUMBNAIL_STUDIO_NO_HERO" in str(exc):
            click.echo(
                "WARNING: live-mode thumbnails need either --reference-frames or configured "
                "AI image providers; continuing without a thumbnail."
            )
            return None
        raise
    except Exception as exc:
        logger.warning("live_prepare_thumbnail_failed", error=str(exc)[:200])
        click.echo(f"WARNING: thumbnail generation failed ({exc}); continuing without a thumbnail.")
        return None


@live_group.command(name="apply")
@click.option("--broadcast-id", required=True)
@click.option("--yes", is_flag=True, default=False)
def live_apply_cmd(broadcast_id: str, yes: bool) -> None:
    """Thin pointer command: never writes to YouTube itself. Without --yes,
    this is a pure dry run that prints what would happen next.
    """
    from src.application.services import optimization_flow

    if not yes:
        click.echo("Dry run (pass --yes to proceed). This command never writes to YouTube directly.")
        click.echo(f"Next steps: python -m src.interfaces.cli.main approve {broadcast_id}")
        click.echo(f"            python -m src.interfaces.cli.main publish {broadcast_id}")
        return

    try:
        path, changeset = optimization_flow.load_latest_changeset(broadcast_id, "READY_FOR_REVIEW")
        click.echo(f"Found READY_FOR_REVIEW changeset: {changeset.get('changeset_id')} ({path})")
    except FileNotFoundError as exc:
        click.echo(str(exc))

    click.echo("This command does not reimplement the approve/publish state machine.")
    click.echo(f"Run: python -m src.interfaces.cli.main approve {broadcast_id}")
    click.echo(f"Then: python -m src.interfaces.cli.main publish {broadcast_id}")


def register(cli) -> None:
    cli.add_command(live_group)
