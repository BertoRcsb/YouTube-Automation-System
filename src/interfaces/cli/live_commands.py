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
import hashlib
import json
import re
from collections import Counter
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


@click.group(name="live")
def live_group() -> None:
    """Optimize a currently-live or recently-ended YouTube broadcast."""


@live_group.command(name="detect")
@click.option(
    "--status",
    "broadcast_status",
    type=click.Choice(["active", "upcoming", "completed"]),
    default="active",
)
def live_detect_cmd(broadcast_status: str) -> None:
    """List the authenticated user's live broadcasts matching --status."""

    async def _run():
        yt = await _build_youtube_client_async()
        return await yt.list_live_broadcasts(broadcast_status=broadcast_status)

    broadcasts = asyncio.run(_run())
    if not broadcasts:
        click.echo(f"No broadcasts found with status={broadcast_status}")
        return

    rows = [
        (
            "broadcast_id",
            "title",
            "life_cycle_status",
            "privacy_status",
            "scheduled_start",
            "actual_start",
        )
    ]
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


@live_group.command(name="research")
@click.option("--broadcast-id", required=True)
@click.option("--game", required=True)
@click.option(
    "--output", "output_path", type=click.Path(dir_okay=False, path_type=Path), default=None
)
def live_research_cmd(broadcast_id: str, game: str, output_path: Path | None) -> None:
    """Collect fresh own-channel, Brazilian, and international live evidence."""

    async def _run() -> tuple[Path, dict]:
        yt = await _build_youtube_client_async()
        video = await yt.get_video_details(broadcast_id)
        payload = await _collect_live_research(yt, video=video, game=game)
        target = output_path or (
            Path("storage/working/live_optimizations")
            / f"{datetime.now(UTC).date().isoformat()}_{broadcast_id}"
            / "research.youtube.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        _validated, evidence = _load_live_research(
            target,
            expected_channel_id=str(video.get("channel_id") or ""),
            expected_game=game,
        )
        return target, evidence

    target, evidence = asyncio.run(_run())
    click.echo("Live Research Complete")
    click.echo("=" * 50)
    click.echo(f"Research: {target}")
    click.echo(f"Own metrics: {evidence['own_metrics_count']}")
    click.echo(f"Brazilian references: {evidence['brazilian_reference_count']}")
    click.echo(f"International references: {evidence['international_reference_count']}")
    click.echo(f"vidIQ used: {evidence['vidiq_used']}")


async def _collect_live_research(yt, *, video: dict, game: str) -> dict:
    from src.infrastructure.trends.channel_history_provider import WebTrendProvider
    from src.infrastructure.trends.youtube_search_provider import SearchProvider

    observed_at = datetime.now(UTC).isoformat()
    channel_id = str(video.get("channel_id") or "")
    search = SearchProvider(yt)
    normalized_game = game.replace("PS5", "").strip()
    br_query = f'"{normalized_game}" Brasil português PS5 gameplay live'
    international_query = f"{normalized_game} PS5 live stream"
    br_results, international_results, own_history = await asyncio.gather(
        search.search(
            br_query,
            region="BR",
            language="pt",
            max_results=25,
            order="relevance",
            video_duration="long",
        ),
        search.search(
            international_query,
            region="US",
            language="en",
            max_results=25,
            order="viewCount",
            video_duration="long",
        ),
        WebTrendProvider(yt).trends(query=game),
    )
    own_history = [
        item
        for item in own_history
        if float(item.get("duration_seconds") or 0) >= 1200
        and "shorts" not in str(item.get("title") or "").casefold()
    ]

    # Native Analytics is optional. Search/history research remains usable if
    # this OAuth scope or endpoint is unavailable; unavailable values stay null.
    analytics_payload: dict[str, object] = {
        "status": "UNAVAILABLE",
        "provider": "YOUTUBE_ANALYTICS",
        "reason": "not_collected",
    }
    try:
        from datetime import date, timedelta

        from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient

        analytics = YouTubeAnalyticsClient(yt.credentials)
        end = date.today() - timedelta(days=2)  # Analytics has reporting latency.
        rows = await analytics.get_video_metrics(
            [str(item.get("video_id")) for item in own_history if item.get("video_id")],
            end - timedelta(days=27),
            end,
        )
        analytics_payload = {
            "status": "AVAILABLE" if rows else "EMPTY",
            "provider": "YOUTUBE_ANALYTICS",
            "fetched_at": observed_at,
            "window_days": 28,
            "recent_videos": rows,
        }
    except Exception as exc:
        analytics_payload = {
            "status": "UNAVAILABLE",
            "provider": "YOUTUBE_ANALYTICS",
            "reason": type(exc).__name__,
        }

    def select_market(results: list[dict], market: str) -> list[dict]:
        selected: list[dict] = []
        seen: set[str] = set()
        for item in results:
            video_id = str(item.get("video_id") or "")
            reference_channel_id = str(item.get("channel_id") or "")
            if not video_id or video_id in seen or reference_channel_id == channel_id:
                continue
            seen.add(video_id)
            selected.append(
                {
                    "channel_id": reference_channel_id or str(item.get("channel") or "unknown"),
                    "channel_title": item.get("channel"),
                    "market": market,
                    "observed_at": observed_at,
                    "published_at": item.get("published_at"),
                    "thumbnail": item.get("thumbnail"),
                    "title": item.get("title"),
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "video_id": video_id,
                }
            )
            if len(selected) == 10:
                break
        return selected

    brazilian = select_market(br_results, "BR")
    brazilian_ids = {item["video_id"] for item in brazilian}
    international = select_market(
        [item for item in international_results if item.get("video_id") not in brazilian_ids],
        "INTERNATIONAL",
    )
    all_reference_ids = [item["video_id"] for item in [*brazilian, *international]]
    enriched = await yt.enrich_video_metadata(all_reference_ids)
    for reference in [*brazilian, *international]:
        details = enriched.get(reference["video_id"])
        reference["metrics"] = {
            "comments": details.comment_count if details else None,
            "duration_seconds": details.duration_seconds if details else None,
            "likes": details.like_count if details else None,
            "views": details.view_count if details else None,
        }

    own_views = [int(item["views"]) for item in own_history if item.get("views") is not None]
    own_likes = [int(item["likes"]) for item in own_history if item.get("likes") is not None]
    own_metrics = [
        {
            "name": "recent_video_count",
            "observed_at": observed_at,
            "source": "CHANNEL_HISTORY",
            "status": "MEASURED",
            "value": len(own_history),
        },
        {
            "name": "recent_average_views",
            "observed_at": observed_at,
            "source": "CHANNEL_HISTORY",
            "status": "MEASURED" if own_views else "UNAVAILABLE",
            "value": round(sum(own_views) / len(own_views), 2) if own_views else None,
        },
        {
            "name": "recent_average_likes",
            "observed_at": observed_at,
            "source": "CHANNEL_HISTORY",
            "status": "MEASURED" if own_likes else "UNAVAILABLE",
            "value": round(sum(own_likes) / len(own_likes), 2) if own_likes else None,
        },
    ]

    stopwords = {
        "and",
        "ao",
        "arma",
        "com",
        "gameplay",
        "live",
        "no",
        "of",
        "on",
        "para",
        "ps5",
        "reforger",
        "the",
        "uma",
        "vivo",
    }
    words = Counter(
        token
        for reference in [*brazilian, *international]
        for token in re.findall(r"[a-zà-ÿ0-9]+", str(reference.get("title") or "").casefold())
        if len(token) > 2 and token not in stopwords
    )
    keywords = [
        {"keyword": keyword, "mention_count": count, "source": "YOUTUBE_SEARCH_TITLES"}
        for keyword, count in words.most_common(15)
    ]
    keywords.insert(0, {"keyword": game.casefold(), "source": "SEED_QUERY"})

    learning_context = _live_learning_context(game=game, channel_id=channel_id)
    _persist_live_research_ledgers(
        broadcast_id=str(video.get("video_id") or ""),
        game=game,
        channel_id=channel_id,
        observed_at=observed_at,
        brazilian=brazilian,
        international=international,
        own_history=own_history,
        analytics=analytics_payload,
    )

    return {
        "brazilian_references": brazilian,
        "channel_id": channel_id,
        "game": game,
        "generated_at": observed_at,
        "international_references": international,
        "youtube_analytics": analytics_payload,
        "learning_context": learning_context,
        "keywords": keywords,
        "own_history": own_history,
        "own_metrics": own_metrics,
        "provenance": [
            {"observed_at": observed_at, "query": br_query, "source": "YOUTUBE_SEARCH_BR"},
            {
                "observed_at": observed_at,
                "query": international_query,
                "source": "YOUTUBE_SEARCH_INTERNATIONAL",
            },
            {"observed_at": observed_at, "source": "CHANNEL_HISTORY"},
        ],
        "vidiq_used": False,
    }


def _live_learning_context(*, game: str, channel_id: str) -> dict:
    from src.application.services.learning.ledger_store import load_ledger

    context = {}
    for ledger_name in (
        "channel_performance",
        "market_benchmarks",
        "seo_packaging",
        "live_performance",
    ):
        ledger = load_ledger(ledger_name)
        selected = []
        for key, record in ledger.items():
            if not isinstance(record, dict):
                continue
            for observation in record.get("observations", []):
                dimensions = observation.get("dimensions", {})
                if dimensions.get("channel_id") not in (None, channel_id):
                    continue
                if dimensions.get("game") not in (None, game):
                    continue
                selected.append({"key": key, **observation})
        context[ledger_name] = selected
    return context


def _persist_live_research_ledgers(
    *,
    broadcast_id: str,
    game: str,
    channel_id: str,
    observed_at: str,
    brazilian: list[dict],
    international: list[dict],
    own_history: list[dict],
    analytics: dict,
) -> None:
    from src.application.services.learning.ledger_store import record_observation

    dimensions = {"game": game, "channel_id": channel_id, "format": "live"}
    base = Path(__import__("os").getenv("STORAGE_PATH", "storage")) / "learning"
    for market, references in (("BR", brazilian), ("INTERNATIONAL", international)):
        for ref in references:
            evidence_id = f"live-research:{broadcast_id}:{market}:{ref['video_id']}"
            record_observation(
                "market_benchmarks",
                f"{game}:{market}:reference_count",
                value=1,
                source="youtube_search",
                evidence_id=evidence_id,
                observed_at=observed_at,
                dimensions={
                    **dimensions,
                    "market": market,
                    "video_id": ref["video_id"],
                    "url": ref["url"],
                    "title": ref["title"],
                },
                base_dir=base,
            )
    for metric in ("views", "likes"):
        values: list[int | float] = []
        for item in own_history:
            metric_value = item.get(metric)
            if metric_value is None:
                continue
            if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)):
                raise ValueError(f"Invalid live history metric: {metric}")
            values.append(metric_value)
        value = sum(values) / len(values) if values else None
        record_observation(
            "channel_performance",
            f"{channel_id}:live_history_avg_{metric}",
            value=value,
            source="youtube_data_channel_history",
            evidence_id=f"live-history:{broadcast_id}:{metric}",
            observed_at=observed_at,
            dimensions=dimensions,
            base_dir=base,
        )
    record_observation(
        "live_performance",
        f"{broadcast_id}:analytics_status",
        value=None,
        source="youtube_analytics",
        evidence_id=f"live-analytics:{broadcast_id}",
        observed_at=observed_at,
        dimensions={**dimensions, "status": analytics.get("status")},
        base_dir=base,
    )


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


async def _score_title_optionally(
    title: str,
    description: str,
    research_payload: dict | None = None,
) -> dict | None:
    try:
        from src.application.services.title_scorer import TitleScorer

        research_payload = research_payload or {}
        comparable_videos = [
            *research_payload.get("brazilian_references", []),
            *research_payload.get("international_references", []),
        ]
        return TitleScorer().score_title_candidate(
            title,
            keywords=research_payload.get("keywords", []),
            trending=comparable_videos,
            narrative=description,
        )
    except Exception as exc:
        logger.warning("live_prepare_title_score_failed", error=str(exc)[:200])
        return None


@live_group.command(name="prepare")
@click.option("--active", is_flag=True, default=False)
@click.option("--broadcast-id", default=None)
@click.option("--game", required=True)
@click.option("--hook", default=None, help="Short phrase for the title template's {hook} slot.")
@click.option(
    "--intro",
    default=None,
    help=(
        "Day-specific opening paragraph for the description template's {context} slot. "
        "Keeps consecutive lives from shipping an identical description."
    ),
)
@click.option(
    "--server", default=None, help="Server name for the title/description template's {server} slot."
)
@click.option(
    "--privacy",
    "privacy_status_after",
    type=click.Choice(["private", "unlisted", "public"]),
    default=None,
    help="Approved target privacy; omitted means preserve the current value.",
)
@click.option("--thumbnail/--no-thumbnail", default=True)
@click.option(
    "--thumbnail-path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Use an already reviewed local thumbnail instead of generating one.",
)
@click.option(
    "--reference-frames",
    default=None,
    help="Directory of frame images for the thumbnail studio (live mode has no local video).",
)
@click.option("--providers", default=None)
@click.option(
    "--research",
    "research_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
    help="Fresh research JSON with own history plus at least 10 BR and 10 international references.",
)
@click.option(
    "--session-id",
    default=None,
    help="Optional: session ID to transition to READY_FOR_REVIEW after prepare succeeds.",
)
def live_prepare_cmd(
    active: bool,
    broadcast_id: str | None,
    game: str,
    hook: str | None,
    intro: str | None,
    server: str | None,
    privacy_status_after: str | None,
    thumbnail: bool,
    thumbnail_path: Path | None,
    reference_frames: str | None,
    providers: str | None,
    research_path: Path,
    session_id: str | None,
) -> None:
    """Propose SEO metadata (+ optional thumbnail) for a live/recently-live
    broadcast. Never writes to YouTube -- only proposes a local changeset.
    """
    if bool(active) == bool(broadcast_id):
        raise click.ClickException("Pass exactly one of --active or --broadcast-id")
    if thumbnail_path is not None and not thumbnail:
        raise click.ClickException("--thumbnail-path cannot be combined with --no-thumbnail")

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

        if not isinstance(target_id, str) or not target_id.strip():
            raise click.ClickException("Missing valid broadcast ID")
        video = await yt.get_video_details(target_id)
        snapshot = optimization_flow.write_snapshot(target_id, video)
        research_payload, research_evidence = _load_live_research(
            research_path,
            expected_channel_id=str(video.get("channel_id") or ""),
            expected_game=game,
        )

        templates = SeriesTemplates.load()
        entry = templates.match(game)
        research_evidence["identity_template"] = (
            "APPROVED_SERIES_TEMPLATE" if entry else "NO_MATCHED_TEMPLATE"
        )

        if entry:
            live_entry = _live_template_entry(entry)
            title_after = templates.render_title(live_entry, hook=hook or "", server=server or "")
            # `context` carries the day-specific opening paragraph (`--intro`),
            # not the server: the live description template already hardcodes
            # the real server name/mode (see
            # config/knowledge/series_templates.yaml live_description_template),
            # so passing `server` here would just duplicate the "Servidor:" line.
            description_after = templates.render_description(
                live_entry,
                payoff=hook or "",
                context=intro or "",
                cta=entry.get("comment_cta", ""),
                hashtags=" ".join(entry.get("hashtags", [])),
            )
            tags_after = entry.get("tags_base", []) or video.get("tags", [])
        else:
            title_after = video["title"]
            description_after = video.get("description") or ""
            tags_after = video.get("tags") or []

        score = await _score_title_optionally(title_after, description_after, research_payload)
        if score:
            click.echo(f"Title score: {score.get('TITLE_SCORE')}")

        selected_path = str(thumbnail_path) if thumbnail_path is not None else None
        if thumbnail and thumbnail_path is None:
            selected_path = await _maybe_build_live_thumbnail(
                target_id,
                title_after,
                game,
                reference_frames,
                providers,
                entry,
                research_payload,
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
            evidence=research_evidence,
            privacy_status_after=privacy_status_after,
        )
        changeset["report"] = {
            "status": "READY_FOR_REVIEW",
            "research_sha256": research_evidence["research_sha256"],
            "analytics_status": research_evidence["analytics_status"],
            "learning_observations_recovered": sum(
                len(rows) for rows in research_evidence.get("learning_context", {}).values()
            ),
            "identity_template": research_evidence["identity_template"],
            "remote_write": "NOT_EXECUTED",
        }
        changeset_path = Path(changeset["path"])
        changeset_path.write_text(
            json.dumps(
                {key: value for key, value in changeset.items() if key != "path"},
                indent=2,
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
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
        if privacy_status_after:
            click.echo(f"PRIVACY AFTER: {privacy_status_after}")
        click.echo(f"Changeset: {changeset['changeset_id']}")
        click.echo()
        click.echo(
            f"Run: python -m src.interfaces.cli.main approve {target_id} && "
            f"python -m src.interfaces.cli.main live apply --broadcast-id {target_id} --yes"
        )

    try:
        asyncio.run(_run())
        # If prepare succeeded and session_id is provided, transition to READY_FOR_REVIEW
        if session_id:
            from src.application.services.live_session import LiveSessionStore, SessionState

            store = LiveSessionStore()
            try:
                store.transition(session_id, SessionState.READY_FOR_REVIEW)
                click.echo(f"Session {session_id} transitioned to READY_FOR_REVIEW")
            except Exception as exc:
                click.echo(f"ERROR: Failed to transition session to READY_FOR_REVIEW: {exc}")
                raise
    except Exception:
        raise


def _load_live_research(
    path: Path,
    *,
    expected_channel_id: str,
    expected_game: str,
) -> tuple[dict, dict]:
    """Load and fail closed on incomplete or mismatched live research."""
    try:
        raw = path.read_bytes()
        payload = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise click.ClickException(f"Invalid live research JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise click.ClickException("Live research must be a JSON object")

    channel_id = str(payload.get("channel_id") or "").strip()
    game = str(payload.get("game") or "").strip()
    own_metrics = payload.get("own_metrics")
    brazilian = payload.get("brazilian_references")
    international = payload.get("international_references")
    provenance = payload.get("provenance")

    blockers: list[str] = []
    if not expected_channel_id or channel_id != expected_channel_id:
        blockers.append("research channel_id does not match the live channel")
    if not game or game.casefold() not in expected_game.casefold():
        blockers.append("research game does not match --game")
    if not isinstance(own_metrics, list) or not own_metrics:
        blockers.append("own channel history is missing")
    if not isinstance(brazilian, list) or len(brazilian) < 10:
        blockers.append("fewer than 10 Brazilian references")
    if not isinstance(international, list) or len(international) < 10:
        blockers.append("fewer than 10 international references")
    if not isinstance(provenance, list) or not provenance:
        blockers.append("research provenance is missing")

    for market, references in (("BR", brazilian), ("INTERNATIONAL", international)):
        if not isinstance(references, list):
            continue
        for index, reference in enumerate(references):
            if not isinstance(reference, dict) or not all(
                str(reference.get(field) or "").strip()
                for field in ("channel_id", "video_id", "title", "url", "observed_at")
            ):
                blockers.append(f"{market} reference {index + 1} lacks identifiers or provenance")
                break

    if blockers:
        raise click.ClickException("LIVE_RESEARCH_INSUFFICIENT: " + "; ".join(blockers))

    # Each list was validated above; preserve that invariant for typed consumers.
    assert isinstance(own_metrics, list)
    assert isinstance(brazilian, list)
    assert isinstance(international, list)
    evidence = {
        "research_path": str(path),
        "research_sha256": hashlib.sha256(raw).hexdigest(),
        "own_metrics_count": len(own_metrics),
        "brazilian_reference_count": len(brazilian),
        "international_reference_count": len(international),
        "vidiq_used": bool(payload.get("vidiq_used", False)),
        "learning_context": payload.get("learning_context", {}),
        "analytics_status": (payload.get("youtube_analytics") or {}).get("status", "UNKNOWN"),
    }
    return payload, evidence


async def _maybe_build_live_thumbnail(
    video_id: str,
    title: str,
    game: str | None,
    reference_frames_dir: str | None,
    providers: str | None,
    series_entry: dict | None,
    research_payload: dict,
) -> str | None:
    from pathlib import Path

    from src.application.services.thumbnail_studio import (
        StudioOptions,
        StudioRequest,
        ThumbnailStudio,
    )

    frames: tuple[str, ...] = ()
    if reference_frames_dir:
        ref_dir = Path(reference_frames_dir)
        if ref_dir.exists():
            frames = tuple(
                str(p)
                for p in sorted(ref_dir.iterdir())
                if p.suffix.lower() in (".jpg", ".jpeg", ".png")
            )

    options = StudioOptions.from_env()
    if providers is not None:
        options.image_providers = tuple(p.strip() for p in providers.split(",") if p.strip())

    import os

    from src.infrastructure.secrets import get_secret_provider

    output_dir = str(
        Path(os.getenv("STORAGE_PATH", "./storage")) / "thumbnails_generated" / f"live_{video_id}"
    )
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
        research_payload=research_payload,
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
        click.echo(
            "Dry run (pass --yes to proceed). This command never writes to YouTube directly."
        )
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
