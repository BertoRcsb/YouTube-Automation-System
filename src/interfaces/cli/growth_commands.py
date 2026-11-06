"""CLI for channel-wide growth: real metrics collection, batch SEO optimization,
and platform-ready Shorts generation. Stubs here are filled in by dedicated
work packages (see synthetic-spinning-teapot plan); each stub exits 2 until
implemented.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from uuid import UUID

import click

from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
from src.infrastructure.persistence.repositories.video_repository_impl import (
    VideoRepositoryImpl,
)
from src.infrastructure.persistence.repositories.metrics_repository_impl import (
    MetricsRepositoryImpl,
)
from src.application.use_cases.analytics.collect_analytics import CollectMetricsUseCase


def get_secret_provider():
    """Get configured secret provider."""
    provider_type = os.getenv("SECRET_PROVIDER", "keyring")
    if provider_type == "keyring":
        return KeyringSecretProvider()
    raise ValueError(f"Unknown secret provider: {provider_type}")


def _async_database_url(db_url: str) -> str:
    """Convert synchronous database URL to async."""
    return db_url.replace("postgresql://", "postgresql+asyncpg://")


@click.group(name="growth")
def growth_group() -> None:
    """Channel-wide metrics, batch optimization, and Shorts generation."""


@growth_group.command(name="collect-metrics")
@click.option("--days", type=int, default=28)
@click.option("--video-id", "video_ids", multiple=True)
@click.option("--throttle-qps", type=float, default=1.0)
@click.option("--learn/--no-learn", default=True)
def collect_metrics_command(
    days: int, video_ids: tuple[str, ...], throttle_qps: float, learn: bool
) -> None:
    """Collect real YouTube Analytics metrics for channel videos."""
    try:
        result = asyncio.run(_collect_metrics(days, list(video_ids), throttle_qps, learn))
        click.echo(json.dumps(result, indent=2, default=str))
    except Exception as e:
        click.echo(f"Error collecting metrics: {e}", err=True)
        sys.exit(1)


@growth_group.command(name="metrics-report")
@click.option("--worst", "worst_n", type=int, default=None)
@click.option("--video-id", "video_id", default=None)
def metrics_report_command(worst_n: int | None, video_id: str | None) -> None:
    """Print a metrics table from stored snapshots."""
    try:
        asyncio.run(_metrics_report(worst_n, video_id))
    except Exception as e:
        click.echo(f"Error generating report: {e}", err=True)
        sys.exit(1)


async def _collect_metrics(
    days: int, video_ids: list[str], throttle_qps: float, learn: bool
) -> dict:
    """Internal async implementation for collecting metrics."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    # Get OAuth credentials
    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)
    credentials = await oauth_client.get_authenticated_service()

    # Create YouTube Analytics client
    analytics_client = YouTubeAnalyticsClient(credentials)

    # Create database session
    db_url = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://youtube:youtube@localhost:5432/youtube_automation"
    )
    engine = create_async_engine(_async_database_url(db_url))

    try:
        async with AsyncSession(engine) as session:
            # Create repositories
            video_repo = VideoRepositoryImpl(session)
            metrics_repo = MetricsRepositoryImpl(session)

            # Create and execute use case
            use_case = CollectMetricsUseCase(analytics_client, metrics_repo, video_repo)

            # For now, use a default channel_id since we don't have it from CLI
            # In a real scenario, this would come from authenticated user context
            channel_id = UUID("00000000-0000-0000-0000-000000000000")

            result = await use_case.execute(
                channel_id=channel_id,
                days=days,
                video_ids=video_ids if video_ids else None,
                throttle_qps=throttle_qps,
            )

            # Commit transaction before best-effort learning so the primary job
            # (collecting metrics) is never at risk from the --learn path.
            await session.commit()

        if learn:
            # Scoping decision: we only have the snapshots just collected in THIS run
            # (channel_id-scoped historical snapshots/videos would require repository
            # read methods beyond this file's scope — see Phase 7 notes). We fetch the
            # video metadata (title/tags/duration) for the videos touched in this run
            # via video_repo, outside the now-closed session, using a fresh session.
            try:
                await _learn_from_run(result, video_ids)
            except Exception as exc:
                click.echo(f"Warning: --learn pattern analysis skipped: {exc}", err=True)

        return result
    finally:
        await engine.dispose()


async def _fetch_videos_metadata(video_ids: list[str]) -> list[dict]:
    """Fetch minimal video metadata (video_id, title, tags, duration_seconds) needed by
    niche_pattern_analyzer.analyze() for the given YouTube video IDs, via a fresh DB
    session. Returns [] on any failure (best-effort, never raises)."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    db_url = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://youtube:youtube@localhost:5432/youtube_automation"
    )
    engine = create_async_engine(_async_database_url(db_url))
    try:
        async with AsyncSession(engine) as session:
            video_repo = VideoRepositoryImpl(session)
            videos = []
            for vid in video_ids:
                video = await video_repo.find_by_youtube_id(vid)
                if video is None:
                    continue
                videos.append(
                    {
                        "video_id": vid,
                        "title": getattr(video, "title", "") or "",
                        "tags": getattr(video, "tags", None) or [],
                        "duration_seconds": getattr(video, "duration_seconds", None),
                    }
                )
            return videos
    finally:
        await engine.dispose()


def build_learn_snapshots(result: dict, video_ids: list[str]) -> list[dict]:
    """Build the minimal snapshot list consumable by niche_pattern_analyzer.analyze()
    from this run's collect-metrics result.

    Scoping decision: we intentionally use only the snapshots collected in THIS run
    (not full channel history), since assembling full history would require adding
    read methods to repository files outside this phase's file ownership. The
    `result` dict from CollectMetricsUseCase.execute() does not currently expose the
    raw per-video snapshot values (only counts/failures), so when no video_ids were
    explicitly requested we cannot reconstruct per-video ctr/avg_view_pct here without
    re-querying; this helper is therefore a seam for callers that already have
    snapshot-shaped dicts (e.g. tests, or a future enrichment of `result`). For now it
    returns [] when `result` carries no usable per-video snapshot data, which keeps
    --learn a safe no-op rather than a crash when this scoped data isn't available.
    """
    snapshots = result.get("snapshots_detail") if isinstance(result, dict) else None
    if not snapshots:
        return []
    return list(snapshots)


async def _learn_from_run(result: dict, video_ids: list[str]) -> None:
    """Best-effort: analyze this run's data and persist learned patterns.

    Scoping decision (documented per Phase 7 instructions): uses only the data
    naturally available from this collect-metrics run (the snapshots just collected
    and the subset of videos processed), not full channel history, since reconstructing
    full history cleanly requires repository changes outside this file's ownership.
    """
    from src.application.services.niche_pattern_analyzer import analyze, save_learned_patterns

    snapshots = build_learn_snapshots(result, video_ids)
    if not snapshots:
        return

    videos = await _fetch_videos_metadata(video_ids)
    if not videos:
        return

    analysis_result = analyze(snapshots, videos)
    storage_path = os.getenv("STORAGE_PATH", "./storage")
    save_learned_patterns(analysis_result, storage_path=storage_path)


async def _metrics_report(worst_n: int | None, video_id: str | None) -> None:
    """Internal async implementation for metrics report."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    # Create database session
    db_url = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://youtube:youtube@localhost:5432/youtube_automation"
    )
    engine = create_async_engine(_async_database_url(db_url))

    try:
        async with AsyncSession(engine) as session:
            metrics_repo = MetricsRepositoryImpl(session)

            # Get latest snapshots for all videos (channel_id is ignored by implementation)
            latest = await metrics_repo.latest_per_video("default")

            if not latest:
                click.echo("No metrics found.")
                return

            # If --worst N is specified, filter and sort
            if worst_n is not None:
                # Sort by CTR ascending (worst first) and take the first worst_n
                sorted_videos = sorted(
                    latest.items(), key=lambda x: x[1].get("ctr", 0.0)
                )
                selected = sorted_videos[:worst_n]
            else:
                selected = list(latest.items())

            # Print table
            click.echo(f"{'Video ID':<20} {'Views':>10} {'Impressions':>12} {'CTR':>8} {'Avg View %':>12} {'Collected At':<20}")
            click.echo("-" * 82)

            for vid, metrics in selected:
                ctr = metrics.get("ctr", 0.0)
                avg_view_pct = metrics.get("avg_view_pct", 0.0)
                collected_at = metrics.get("collected_at", "")
                views = metrics.get("views", 0)
                impressions = metrics.get("impressions", 0)

                # Format collected_at as string if it's datetime
                if hasattr(collected_at, "isoformat"):
                    collected_at = collected_at.isoformat()

                click.echo(
                    f"{vid:<20} {views:>10} {impressions:>12} {ctr:>8.4f} {avg_view_pct:>12.2f}% {str(collected_at):<20}"
                )
    finally:
        await engine.dispose()


async def _optimize_channel(
    limit: int = 10, min_age_days: int = 7, throttle_s: float = 2.0
) -> dict:
    """Internal async implementation for channel optimization."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from src.application.use_cases.channel.optimize_channel import OptimizeChannelUseCase

    # Get OAuth credentials (needed for fetch_video_details)
    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)
    await oauth_client.get_authenticated_service()

    # Create database session
    db_url = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://youtube:youtube@localhost:5432/youtube_automation"
    )
    engine = create_async_engine(_async_database_url(db_url))

    try:
        async with AsyncSession(engine) as session:
            # Create repositories
            video_repo = VideoRepositoryImpl(session)
            metrics_repo = MetricsRepositoryImpl(session)

            # For now, use a default channel_id since we don't have it from CLI
            # In a real scenario, this would come from authenticated user context
            channel_id = UUID("00000000-0000-0000-0000-000000000000")

            # Create and execute use case
            use_case = OptimizeChannelUseCase(video_repo, metrics_repo)

            storage_path = os.getenv("STORAGE_PATH", "./storage")
            result = await use_case.execute(
                channel_id=channel_id,
                limit=limit,
                min_age_days=min_age_days,
                throttle_s=throttle_s,
                niche_median_ctr=0.05,  # Default niche median CTR
                storage_path=storage_path,
            )

            # Commit transaction
            await session.commit()

            return result
    finally:
        await engine.dispose()


@growth_group.command(name="optimize-channel")
@click.option("--limit", type=int, default=10)
@click.option("--min-age-days", type=int, default=7)
@click.option("--throttle-s", type=float, default=2.0)
def optimize_channel_command(limit: int, min_age_days: int, throttle_s: float) -> None:
    """Rank published videos and generate SEO changesets for the worst performers."""
    try:
        result = asyncio.run(
            _optimize_channel(limit=limit, min_age_days=min_age_days, throttle_s=throttle_s)
        )
        click.echo(json.dumps(result, indent=2, default=str))
    except Exception as e:
        click.echo(f"Error optimizing channel: {e}", err=True)
        sys.exit(1)


@growth_group.command(name="review-batch")
@click.argument("batch_id")
def review_batch_command(batch_id: str) -> None:
    """Show a summary table for a batch of optimization changesets."""
    try:
        asyncio.run(_review_batch(batch_id))
    except Exception as e:
        click.echo(f"Error reviewing batch: {e}", err=True)
        sys.exit(1)


@growth_group.command(name="apply-batch")
@click.argument("batch_id")
@click.option("--throttle-s", type=float, default=5.0)
def apply_batch_command(batch_id: str, throttle_s: float) -> None:
    """Apply approved changesets from a batch to YouTube."""
    try:
        asyncio.run(_apply_batch(batch_id, throttle_s))
    except Exception as e:
        click.echo(f"Error applying batch: {e}", err=True)
        sys.exit(1)


@growth_group.command(name="generate-shorts")
@click.argument("video_id")
@click.option("--platforms", default="tiktok,reels")
@click.option("--max-clips", type=int, default=3)
@click.option("--execute", is_flag=True)
def generate_shorts_command(video_id: str, platforms: str, max_clips: int, execute: bool) -> None:
    """Generate platform-ready vertical Shorts from high-value moments."""
    try:
        result = asyncio.run(_generate_shorts(video_id, platforms, max_clips, execute))
        click.echo(json.dumps(result, indent=2, default=str))
    except Exception as e:
        click.echo(f"Error generating shorts: {e}", err=True)
        sys.exit(1)


async def _generate_shorts(video_id: str, platforms: str, max_clips: int, execute: bool) -> dict:
    """Internal async implementation for generating shorts."""
    from pathlib import Path
    from src.application.use_cases.shorts.generate_platform_shorts import GeneratePlatformShortsUseCase
    from src.application.services.shorts_packager import ShortsPackager

    storage_path = os.getenv("STORAGE_PATH", "./storage")
    state_file = Path(storage_path) / "pipeline_runs" / video_id / "state.json"

    if not state_file.exists():
        raise click.ClickException(f"Analysis not found for: {video_id}")

    # Load state from pipeline run
    state = json.loads(state_file.read_text(encoding="utf-8"))
    outputs = state.get("outputs", {})

    # Parse platforms
    platforms_list = [p.strip() for p in platforms.split(",")]

    # Prepare analysis dict
    analysis = {
        "video_id": video_id,
        "value_signals": outputs.get("value_signals", state.get("value_signals", [])),
        "key_moments": outputs.get("key_moments", state.get("key_moments", [])),
    }

    # Call use case to generate shorts
    use_case = GeneratePlatformShortsUseCase()
    result = await use_case.generate(
        analysis=analysis,
        platforms=platforms_list,
        max_clips=max_clips,
        execute=execute,
        source_video_path=outputs.get("rendered_file", state.get("rendered_file")),
    )

    # Package shorts for each platform
    packager = ShortsPackager()
    manifests = {}

    for platform in platforms_list:
        if platform in result.get("platforms", {}):
            platform_result = result["platforms"][platform]
            clips = platform_result.get("clips", [])

            manifest = packager.package(
                video_id=video_id,
                run_id=video_id,
                platform=platform,
                clips=clips,
                content_identity=outputs.get("content_identity", state.get("content_identity", {})),
                storage_path=storage_path,
            )
            manifests[platform] = manifest

    return {"platforms": manifests}


async def _review_batch(batch_id: str) -> None:
    """Internal async implementation for reviewing a batch."""
    from pathlib import Path

    storage_path = os.getenv("STORAGE_PATH", "./storage")
    batch_file = Path(storage_path) / "changesets" / "batches" / f"{batch_id}.json"

    if not batch_file.exists():
        raise click.ClickException(f"Batch not found: {batch_id}")

    batch_data = json.loads(batch_file.read_text())
    videos = batch_data.get("videos", [])

    # Print table
    click.echo(f"{'Video ID':<20} {'Score':>10} {'State':<25}")
    click.echo("-" * 55)

    for video in videos:
        video_id = video.get("video_id", "")
        score = video.get("score", 0.0)
        state = video.get("state", "UNKNOWN")
        click.echo(f"{video_id:<20} {score:>10.4f} {state:<25}")


async def _apply_batch(batch_id: str, throttle_s: float) -> None:
    """Internal async implementation for applying a batch of changesets."""
    from pathlib import Path
    from src.application.services.optimization_flow import (
        load_latest_changeset,
        compare_before_to_remote,
        verify_after_publish,
    )
    from src.infrastructure.youtube.youtube_client import YouTubeClient

    storage_path = os.getenv("STORAGE_PATH", "./storage")
    batch_file = Path(storage_path) / "changesets" / "batches" / f"{batch_id}.json"

    if not batch_file.exists():
        raise click.ClickException(f"Batch not found: {batch_id}")

    batch_data = json.loads(batch_file.read_text())
    videos = batch_data.get("videos", [])

    # Get OAuth credentials and YouTube client
    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)
    credentials = await oauth_client.get_authenticated_service()
    youtube_client = YouTubeClient(credentials)

    # Track results
    applied_count = 0
    skipped_count = 0
    failed_count = 0

    for i, video_entry in enumerate(videos):
        video_id = video_entry.get("video_id")

        try:
            # Load the changeset to check its state
            try:
                changeset_path, changeset = load_latest_changeset(video_id, "APPROVED")
            except FileNotFoundError:
                # Not approved, skip
                video_entry["state"] = "SKIPPED"
                skipped_count += 1
                click.echo(f"Skipping {video_id}: not approved")
                continue

            # Fetch current remote state before applying
            before_remote = await youtube_client.get_video_details(video_id)

            # Check for drift
            drift_errors = compare_before_to_remote(changeset, before_remote)
            if drift_errors:
                video_entry["state"] = "SKIPPED_REMOTE_CHANGED"
                skipped_count += 1
                click.echo(f"Skipping {video_id}: remote changed ({', '.join(drift_errors)})")
                continue

            # Apply the metadata update
            await youtube_client.update_video_metadata(
                video_id=video_id,
                title=changeset["after"]["title"],
                description=changeset["after"]["description"],
                tags=changeset["after"]["tags"],
            )

            # Verify the update
            after_remote = await youtube_client.get_video_details(video_id)
            verify_errors = verify_after_publish(changeset, before_remote, after_remote)

            if verify_errors:
                video_entry["state"] = "APPLIED_UNVERIFIED"
                click.echo(f"Applied {video_id} but verification failed: {verify_errors}")
                failed_count += 1
            else:
                video_entry["state"] = "APPLIED"
                click.echo(f"Successfully applied {video_id}")
                applied_count += 1

        except Exception as e:
            video_entry["state"] = "FAILED"
            video_entry["error"] = str(e)
            failed_count += 1
            click.echo(f"Failed to apply {video_id}: {e}", err=True)

        # Throttle between applications (but not after the last one)
        if i < len(videos) - 1:
            await asyncio.sleep(throttle_s)

    # Rewrite the batch file with updated states
    batch_file.write_text(json.dumps(batch_data, indent=2, ensure_ascii=False, sort_keys=True))

    # Summary
    click.echo()
    click.echo(f"Applied: {applied_count}, Skipped: {skipped_count}, Failed: {failed_count}")


def register(cli: click.Group) -> None:
    cli.add_command(growth_group)
