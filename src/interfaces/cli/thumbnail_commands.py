"""CLI for the Thumbnail Studio: generate/score/adopt/apply thumbnails.

No command in this file performs a remote YouTube write without explicit
opt-in (``--adopt``/``--apply``/``--yes``), matching this repo's "no remote
write without explicit approval" convention (see AGENTS.md).
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import tempfile
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click
import structlog

from src.application.services.thumbnail_studio import StudioOptions, StudioRequest, ThumbnailStudio
from src.infrastructure.imaging.metrics import dhash, hash_distance, image_metrics
from src.infrastructure.video.ytdlp_downloader import YtDlpDownloader, YtDlpError

logger = structlog.get_logger(__name__)


def _storage_root() -> Path:
    return Path(os.getenv("STORAGE_PATH", "./storage"))


def _load_state(run_id: str) -> tuple[Path, dict]:
    state_path = _storage_root() / "pipeline_runs" / run_id / "state.json"
    if not state_path.exists():
        raise click.ClickException(f"No pipeline run state found at {state_path}")
    try:
        state = json.loads(state_path.read_text())
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"Could not parse {state_path}: {exc}") from exc
    return state_path, state


def _save_state(state_path: Path, state: dict) -> None:
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str))


def _assert_not_published(outputs: dict) -> None:
    if outputs.get("remote_fingerprint"):
        raise click.ClickException(
            "This run's release is already published (outputs.remote_fingerprint present); "
            "the thumbnail/package is immutable once published."
        )


def _print_candidates_table(candidates: list) -> None:
    rows = [("concept", "path", "studio_score")]
    for c in candidates:
        d = c.to_state_dict() if hasattr(c, "to_state_dict") else c
        rows.append(
            (
                str(d.get("concept") or d.get("concept_id")),
                str(d.get("path") or d.get("image_path")),
                str(d.get("studio_score")),
            )
        )
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    for r in rows:
        click.echo("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)))


async def _build_youtube_client_async():
    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    return YouTubeClient(credentials)


def _build_youtube_client():
    """Sync wrapper for use at CLI command top level (no running event loop yet)."""
    return asyncio.run(_build_youtube_client_async())


def _download_bytes(url: str) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "youtube-automation-thumbnail-cli/1"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = response.read(10 * 1024 * 1024)
        if not isinstance(payload, bytes):
            raise ValueError("Thumbnail download returned invalid bytes")
        return payload


def _best_thumbnail_url(thumbnails: dict) -> str | None:
    for key in ("maxres", "standard", "high", "medium", "default"):
        entry = thumbnails.get(key)
        if isinstance(entry, dict):
            url = entry.get("url")
            if isinstance(url, str) and url:
                return url
    return None


async def _maybe_build_vidiq_tools(options: StudioOptions, secret_provider) -> Any | None:
    if "vidiq" not in options.image_providers:
        return None
    try:
        from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
        from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
        from src.infrastructure.vidiq.settings import VidIQSettings
        from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

        settings = VidIQSettings()
        client = VidIQMcpClient(settings, secret_provider)
        await client.connect()
        guard = CreditBudgetGuard(
            CreditPolicy(
                allow_credit_usage=settings.allow_credit_usage,
                max_credits_per_video=options.vidiq_max_credits,
            )
        )
        return VidIQThumbnailTools(client, guard, known_costs=settings.known_costs)
    except Exception as exc:
        logger.warning("thumbnail_cli_vidiq_init_failed", error=str(exc)[:200])
        return None


def _apply_cli_overrides(
    options: StudioOptions, *, providers, max_images, max_cost_usd, no_vidiq, vidiq_credits, judge
) -> StudioOptions:
    if providers is not None:
        parsed = tuple(p.strip() for p in providers.split(",") if p.strip())
        options.image_providers = parsed
    if no_vidiq:
        options.image_providers = tuple(p for p in options.image_providers if p != "vidiq")
    if max_images is not None:
        options.max_generated_images = max_images
    if max_cost_usd is not None:
        options.max_cost_usd = max_cost_usd
    if vidiq_credits is not None:
        options.vidiq_max_credits = vidiq_credits
    if judge is not None:
        options.judge_mode = judge
    return options


async def _run_id_mode(run_id: str, options: StudioOptions, adopt: bool) -> None:
    from src.infrastructure.secrets import get_secret_provider

    state_path, state = _load_state(run_id)
    outputs = state.get("outputs", {})

    video_path = outputs.get("rendered_file") or outputs.get("input")
    if not video_path or not Path(video_path).exists():
        raise click.ClickException(
            f"No usable local video found for run {run_id} (rendered_file/input missing on disk)"
        )

    output_dir = str(_storage_root() / "thumbnails_generated" / run_id)
    request = StudioRequest(
        run_id=run_id,
        output_dir=output_dir,
        title=outputs.get("final_title") or "",
        game=outputs.get("game"),
        identity=outputs.get("content_identity") or {},
        key_moments=outputs.get("key_moments") or [],
        duration=float(outputs["duration"]) if outputs.get("duration") else None,
        video_path=video_path,
        rendered_path=outputs.get("rendered_file"),
        source_probe=outputs.get("source_probe") or {},
        brief=outputs.get("thumbnail_brief"),
        research_payload=outputs.get("thumbnail_research") or {},
        concepts=(outputs.get("thumbnail_concepts") or {}).get("concepts", []),
        options=options,
    )

    studio = ThumbnailStudio.from_env(get_secret_provider())
    result = await studio.run(request)
    _print_candidates_table(result.candidates)
    click.echo(
        f"\nSelected: {result.selected_concept} -> {result.selected_path} ({result.generation_mode})"
    )

    if adopt:
        _assert_not_published(outputs)
        outputs["thumbnail_winner"] = result.selected_path
        outputs["thumbnail_winner_concept"] = result.selected_concept
        outputs["thumbnail_evaluation"] = result.evaluation_payload
        outputs["package_pair_audit"] = result.pair_audit
        outputs["thumbnail_studio"] = {
            "report": result.report_path,
            "receipt": result.receipt_path,
            "mode": result.generation_mode,
            "costs": result.costs,
        }
        state["outputs"] = outputs
        _save_state(state_path, state)
        click.echo(f"Adopted winner into {state_path}")


async def _video_id_mode(
    video_id: str,
    game: str | None,
    options: StudioOptions,
    reference_frames_dir: str | None,
    do_apply: bool,
    keep_best: bool,
) -> None:
    yt = await _build_youtube_client_async()
    details = await yt.get_video_details(video_id)

    if reference_frames_dir:
        ref_dir = Path(reference_frames_dir)
        frames = sorted(
            p for p in ref_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")
        )
        if not frames:
            raise click.ClickException(f"No image files found under {ref_dir}")
        reference_frames = tuple(str(p) for p in frames)
    else:
        downloader = YtDlpDownloader()
        try:
            duration = downloader.probe_duration(video_id)
        except YtDlpError as exc:
            raise click.ClickException(str(exc)) from exc
        n = 8
        window = 4.0
        if duration <= 0:
            raise click.ClickException(f"yt-dlp reported non-positive duration for {video_id}")
        step = max(duration / n, window)
        sections = []
        for i in range(n):
            start = min(i * step, max(duration - window, 0.0))
            end = min(start + window, duration)
            if end > start:
                sections.append((round(start, 2), round(end, 2)))
        out_dir = _storage_root() / "thumbnails_generated" / f"video_{video_id}" / "refs"
        try:
            section_paths = downloader.download_sections(video_id, sections, out_dir)
        except YtDlpError as exc:
            raise click.ClickException(str(exc)) from exc
        if not section_paths:
            raise click.ClickException("yt-dlp produced no reference frame/section files")

        from src.application.services.frames import extract_frame

        frame_paths = []
        for section_path in section_paths:
            frame_path = section_path.with_suffix(".jpg")
            if extract_frame(str(section_path), 1.0, str(frame_path)):
                frame_paths.append(frame_path)
        if not frame_paths:
            raise click.ClickException(
                "could not extract any still frame from the downloaded sections"
            )
        reference_frames = tuple(str(p) for p in frame_paths)

    from src.application.services.thumbnail_pipeline import (
        ThumbnailConceptService,
        ThumbnailResearchService,
    )
    from src.infrastructure.secrets import get_secret_provider

    secret_provider = get_secret_provider()
    research_service = ThumbnailResearchService(youtube_client=yt, secret_provider=secret_provider)
    research = await research_service.build_researched(
        run_id=f"video_{video_id}",
        video_id=video_id,
        title=details.get("title") or "",
        game=game,
        evidence_ids=[],
        queries_used=[details.get("title") or "", game or ""],
    )
    concepts = ThumbnailConceptService().build(
        run_id=f"video_{video_id}",
        video_id=video_id,
        title=details.get("title") or "",
        research=research.payload,
        evidence_ids=[research.artifact_id],
        profile={},
    )

    output_dir = str(_storage_root() / "thumbnails_generated" / f"video_{video_id}")
    request = StudioRequest(
        run_id=f"video_{video_id}",
        output_dir=output_dir,
        title=details.get("title") or "",
        game=game,
        identity={},
        key_moments=[],
        duration=float(details.get("duration_seconds") or 0.0) or None,
        video_path=None,
        rendered_path=None,
        source_probe={},
        brief=research.payload.get("brief"),
        research_payload=research.payload,
        concepts=concepts.payload.get("concepts", []),
        reference_frames=reference_frames,
        options=options,
    )

    studio = ThumbnailStudio.from_env(secret_provider, youtube_client=yt)
    result = await studio.run(request)
    _print_candidates_table(result.candidates)
    click.echo(
        f"\nSelected: {result.selected_concept} -> {result.selected_path} ({result.generation_mode})"
    )

    if not do_apply:
        return

    from src.application.services.publication.legacy_write_gate import reject_legacy_remote_write

    reject_legacy_remote_write("thumbnail studio apply")

    old_bytes: bytes | None = None
    old_url = _best_thumbnail_url(details.get("thumbnails") or {})
    if old_url:
        try:
            old_bytes = _download_bytes(old_url)
        except Exception as exc:
            logger.warning("thumbnail_cli_old_fetch_failed", error=str(exc)[:200])

    await yt.set_thumbnail(video_id, result.selected_path)
    click.echo(f"Applied thumbnail to video {video_id}.")

    refreshed = await yt.get_video_details(video_id)
    new_url = _best_thumbnail_url(refreshed.get("thumbnails") or {})
    distance = None
    if new_url:
        try:
            remote_bytes = _download_bytes(new_url)
            from PIL import Image

            local_img = Image.open(result.selected_path)
            remote_img = Image.open(io.BytesIO(remote_bytes))
            distance = hash_distance(dhash(local_img), dhash(remote_img))
            click.echo(f"dHash distance (local vs remote): {distance}")
        except Exception as exc:
            logger.warning("thumbnail_cli_dhash_verify_failed", error=str(exc)[:200])

    if keep_best:
        vidiq_tools = await _maybe_build_vidiq_tools(options, secret_provider)
        if vidiq_tools is not None and old_bytes is not None:
            try:
                old_score = await vidiq_tools.score(
                    image=old_bytes, title=details.get("title"), video_id=video_id
                )
                new_score = await vidiq_tools.score(
                    image=Path(result.selected_path).read_bytes(),
                    title=details.get("title"),
                    video_id=video_id,
                )
                click.echo(f"vidIQ score old={old_score.score} new={new_score.score}")
                if new_score.score < old_score.score:
                    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                        tmp.write(old_bytes)
                        tmp_path = tmp.name
                    await yt.set_thumbnail(video_id, tmp_path)
                    click.echo("kept the previous thumbnail, new one scored lower")
            except Exception as exc:
                logger.warning("thumbnail_cli_keep_best_failed", error=str(exc)[:200])
        elif vidiq_tools is None:
            click.echo("vidIQ not configured; skipping --keep-best comparison")


@click.group(name="thumbnail")
def thumbnail_group() -> None:
    """Generate, score, and apply thumbnails via the Thumbnail Studio."""


@thumbnail_group.command(name="studio")
@click.option("--run-id", default=None, help="Use an existing local pipeline run's state as input.")
@click.option(
    "--video-id",
    default=None,
    help="A published YouTube video ID (downloads reference frames via yt-dlp).",
)
@click.option("--game", default=None)
@click.option(
    "--providers",
    default=None,
    help="Comma-separated image providers, overrides THUMBNAIL_IMAGE_PROVIDERS.",
)
@click.option("--max-images", type=int, default=None)
@click.option("--max-cost-usd", type=float, default=None)
@click.option("--no-vidiq", is_flag=True, default=False)
@click.option("--vidiq-credits", type=float, default=None)
@click.option("--judge", default=None, type=click.Choice(["first", "all"]))
@click.option(
    "--reference-frames",
    default=None,
    help="Directory of pre-extracted frame images (video-id mode).",
)
@click.option(
    "--adopt",
    is_flag=True,
    default=False,
    help="--run-id mode: adopt the winner as the run's thumbnail_winner.",
)
@click.option(
    "--apply",
    "do_apply",
    is_flag=True,
    default=False,
    help="--video-id mode: apply the winner to the live video.",
)
@click.option("--keep-best", is_flag=True, default=False)
def thumbnail_studio_cmd(
    run_id,
    video_id,
    game,
    providers,
    max_images,
    max_cost_usd,
    no_vidiq,
    vidiq_credits,
    judge,
    reference_frames,
    adopt,
    do_apply,
    keep_best,
) -> None:
    """Run the Thumbnail Studio for either a local pipeline run or a published video."""
    if bool(run_id) == bool(video_id):
        raise click.ClickException(
            "Exactly one of --run-id or --video-id must be given. Usage: thumbnail studio --run-id RUN | --video-id VIDEO_ID"
        )

    options = _apply_cli_overrides(
        StudioOptions.from_env(),
        providers=providers,
        max_images=max_images,
        max_cost_usd=max_cost_usd,
        no_vidiq=no_vidiq,
        vidiq_credits=vidiq_credits,
        judge=judge,
    )

    try:
        if run_id:
            if do_apply:
                raise click.ClickException("--apply is only valid with --video-id")
            asyncio.run(_run_id_mode(run_id, options, adopt))
        else:
            if adopt:
                raise click.ClickException("--adopt is only valid with --run-id")
            asyncio.run(
                _video_id_mode(video_id, game, options, reference_frames, do_apply, keep_best)
            )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(f"thumbnail studio failed: {exc}") from exc


@thumbnail_group.command(name="adopt")
@click.option("--run-id", required=True)
@click.option("--candidate", required=True, help="One of A, B, C, or a direct file path.")
def thumbnail_adopt_cmd(run_id, candidate) -> None:
    """Adopt one of a run's already-generated thumbnail candidates as the winner."""
    state_path, state = _load_state(run_id)
    outputs = state.get("outputs", {})
    _assert_not_published(outputs)

    chosen_path = None
    chosen_concept = candidate
    if candidate in ("A", "B", "C"):
        for item in outputs.get("thumbnails") or []:
            if item.get("concept") == candidate or item.get("concept_id") == candidate:
                chosen_path = item.get("path") or item.get("image_path")
                chosen_concept = candidate
                break
        if not chosen_path:
            raise click.ClickException(
                f"No thumbnail candidate {candidate!r} found in run {run_id}"
            )
    elif Path(candidate).exists():
        chosen_path = candidate
        chosen_concept = "CUSTOM"
    else:
        raise click.ClickException(
            f"Candidate {candidate!r} is not A/B/C and not an existing file path"
        )

    outputs["thumbnail_winner"] = chosen_path
    outputs["thumbnail_winner_concept"] = chosen_concept
    state["outputs"] = outputs
    _save_state(state_path, state)
    click.echo(f"Adopted {chosen_concept} -> {chosen_path} into {state_path}")


@thumbnail_group.command(name="apply")
@click.option("--video-id", required=True)
@click.option("--image", "image_path", required=True, type=click.Path(exists=True))
@click.option("--keep-best", is_flag=True, default=False)
@click.option("--yes", is_flag=True, default=False)
def thumbnail_apply_cmd(video_id, image_path, keep_best, yes) -> None:
    """Set a thumbnail on an already-published video. Dry-run by default; requires --yes to execute."""
    if not yes:
        click.echo(
            f"DRY RUN: would set thumbnail for video {video_id} from {image_path}"
            f"{' with --keep-best comparison' if keep_best else ''}. Re-run with --yes to execute."
        )
        return

    from src.application.services.publication.legacy_write_gate import reject_legacy_remote_write

    reject_legacy_remote_write("thumbnail apply")

    async def _do_apply() -> None:
        yt = await _build_youtube_client_async()
        details = await yt.get_video_details(video_id)
        old_url = _best_thumbnail_url(details.get("thumbnails") or {})
        old_bytes = _download_bytes(old_url) if old_url else None

        await yt.set_thumbnail(video_id, image_path)
        click.echo(f"Applied thumbnail to video {video_id}.")

        refreshed = await yt.get_video_details(video_id)
        new_url = _best_thumbnail_url(refreshed.get("thumbnails") or {})
        threshold = int(os.getenv("MAX_THUMBNAIL_DHASH_DISTANCE", "48"))
        if new_url:
            from PIL import Image

            remote_bytes = _download_bytes(new_url)
            local_img = Image.open(image_path)
            remote_img = Image.open(io.BytesIO(remote_bytes))
            distance = hash_distance(dhash(local_img), dhash(remote_img))
            verdict = "PASS" if distance <= threshold else "FAIL"
            click.echo(f"dHash distance: {distance} (threshold {threshold}) -> {verdict}")

        if keep_best and old_bytes is not None:
            from src.infrastructure.secrets import get_secret_provider

            options = StudioOptions.from_env()
            vidiq_tools = await _maybe_build_vidiq_tools(options, get_secret_provider())
            if vidiq_tools is not None:
                old_score = await vidiq_tools.score(
                    image=old_bytes, title=details.get("title"), video_id=video_id
                )
                new_score = await vidiq_tools.score(
                    image=Path(image_path).read_bytes(),
                    title=details.get("title"),
                    video_id=video_id,
                )
                click.echo(f"vidIQ score old={old_score.score} new={new_score.score}")
                if new_score.score < old_score.score:
                    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                        tmp.write(old_bytes)
                        tmp_path = tmp.name
                    await yt.set_thumbnail(video_id, tmp_path)
                    click.echo("kept the previous thumbnail, new one scored lower")

    try:
        asyncio.run(_do_apply())
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(f"thumbnail apply failed: {exc}") from exc


@thumbnail_group.command(name="score")
@click.option("--image", "image_path", required=True, type=click.Path(exists=True))
@click.option("--video-id", default=None)
@click.option("--no-vidiq", is_flag=True, default=False)
def thumbnail_score_cmd(image_path, video_id, no_vidiq) -> None:
    """Print local image metrics for a thumbnail, optionally with video context and a vidIQ score."""
    from PIL import Image

    img = Image.open(image_path)
    metrics = image_metrics(img)

    title = None
    if video_id:
        try:
            yt = _build_youtube_client()
            details = asyncio.run(yt.get_video_details(video_id))
            title = details.get("title")
            click.echo(f"Video: {video_id} - {title}")
        except Exception as exc:
            click.echo(f"(could not fetch video details: {exc})")

    click.echo(json.dumps(metrics, indent=2))

    if not no_vidiq:
        options = StudioOptions.from_env()
        if "vidiq" in options.image_providers:

            async def _score_vidiq():
                from src.infrastructure.secrets import get_secret_provider

                vidiq_tools = await _maybe_build_vidiq_tools(options, get_secret_provider())
                if vidiq_tools is None:
                    click.echo("vidIQ not available/configured; skipping.")
                    return
                score = await vidiq_tools.score(
                    image=Path(image_path).read_bytes(), title=title, video_id=video_id
                )
                click.echo(
                    json.dumps(
                        asdict(score) if hasattr(score, "__dataclass_fields__") else vars(score),
                        indent=2,
                        default=str,
                    )
                )

            try:
                asyncio.run(_score_vidiq())
            except Exception as exc:
                click.echo(f"(vidIQ scoring failed: {exc})")


def register(cli: click.Group) -> None:
    cli.add_command(thumbnail_group)
