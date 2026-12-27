"""vidIQ MCP CLI commands: auth, doctor, analysis status and processing.

These commands run inside the `api` container (docker compose exec).
No command here ever performs a remote YouTube write.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import click
import structlog

from src.infrastructure.analysis.run_store import AnalysisRunStore
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
from src.infrastructure.vidiq.mcp_client import (
    VidIQMcpAuthError,
    VidIQMcpClient,
    VidIQMcpDependencyError,
)
from src.infrastructure.vidiq.oauth import OAuthCallbackServer, VidIQAuthRequiredError
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.token_storage import SecretProviderMcpTokenStorage
from src.infrastructure.vidiq.vidiq_video_understanding_provider import (
    VidIQVideoUnderstandingProvider,
    extract_balance,
)

logger = structlog.get_logger(__name__)


def build_vidiq_client(
    *,
    interactive: bool = False,
    callback_server: OAuthCallbackServer | None = None,
    on_authorization_url=None,
    settings: VidIQSettings | None = None,
) -> VidIQMcpClient:
    """Composition root for the vidIQ MCP client (always the real client)."""
    from src.infrastructure.secrets import get_secret_provider

    return VidIQMcpClient(
        settings or VidIQSettings(),
        get_secret_provider(),
        interactive=interactive,
        callback_server=callback_server,
        on_authorization_url=on_authorization_url,
    )


def build_vidiq_provider(
    client: VidIQMcpClient,
    *,
    allow_credits: bool,
    allow_paid_job_retry: bool = False,
) -> VidIQVideoUnderstandingProvider:
    """Composition root for the real video understanding provider.

    Mock providers must never be constructed here.
    """
    settings = client.settings
    policy = CreditPolicy(
        allow_credit_usage=allow_credits or settings.allow_credit_usage,
        max_credits_per_video=settings.max_credits_per_video,
        min_credit_reserve=settings.min_credit_reserve,
    )
    return VidIQVideoUnderstandingProvider(
        client,
        CreditBudgetGuard(policy),
        allow_paid_job_retry=allow_paid_job_retry,
    )


def _line(label: str, value: str, width: int = 26) -> str:
    return f"{label} ".ljust(width, ".") + f" {value}"


def _schema_debug_targets() -> set[str]:
    raw = os.getenv("VIDIQ_PRINT_SCHEMAS", "").strip()
    if not raw:
        return set()
    return {item.strip() for item in raw.split(",") if item.strip()}


@click.command(name="vidiq-auth")
def vidiq_auth():
    """Authenticate with the vidIQ MCP server via OAuth."""
    click.echo("vidIQ MCP OAuth")
    click.echo("=" * 50)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        ok = loop.run_until_complete(_vidiq_auth())
    except Exception as exc:
        click.echo(_line("VIDIQ AUTH", f"FAIL ({exc})"))
        sys.exit(1)
    finally:
        loop.close()
    click.echo(_line("VIDIQ AUTH", "PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


async def _vidiq_auth() -> bool:
    from src.infrastructure.secrets import get_secret_provider

    settings = VidIQSettings()

    # 1. If stored tokens already work (or refresh), just validate.
    client = build_vidiq_client(settings=settings)
    storage = SecretProviderMcpTokenStorage(get_secret_provider())
    if await storage.has_tokens():
        try:
            await client.connect()
            tools = await client.list_tools()
            await client.close()
            click.echo(f"Existing session valid ({len(tools)} tools).")
            return True
        except (VidIQAuthRequiredError, VidIQMcpAuthError):
            click.echo("Stored tokens invalid/expired; starting interactive authorization.")
        finally:
            await client.close()

    # 2. Interactive flow with a one-shot callback listener.
    server = OAuthCallbackServer(
        settings.oauth_callback_host, settings.oauth_callback_port, settings.oauth_callback_path
    )
    await server.start()

    def show_url(url: str) -> None:
        click.echo()
        click.echo("Open this URL in your browser to authorize vidIQ:")
        click.echo(f"  {url}")
        click.echo()
        click.echo(f"Waiting for callback on {settings.oauth_redirect_uri} ...")

    client = build_vidiq_client(
        settings=settings,
        interactive=True,
        callback_server=server,
        on_authorization_url=show_url,
    )
    try:
        await client.connect()
        tools = await client.list_tools()
        click.echo(f"Connected. {len(tools)} tools discovered.")
        return True
    finally:
        await client.close()
        await server.stop()


@click.command(name="vidiq-youtube-auth")
def vidiq_youtube_auth():
    """Start or verify vidIQ's separate YouTube account authorization."""
    click.echo("vidIQ YouTube Access")
    click.echo("=" * 50)
    try:
        ok = asyncio.run(_vidiq_youtube_auth())
    except Exception as exc:
        click.echo(_line("YOUTUBE ACCESS", f"FAIL ({exc})"))
        sys.exit(1)
    sys.exit(0 if ok else 1)


async def _vidiq_youtube_auth(echo=click.echo) -> bool:
    client = build_vidiq_client()
    try:
        await client.connect()
        await client.list_tools()
        if not client.capabilities().is_available("youtube_authorization"):
            echo(_line("YOUTUBE ACCESS", "UNAVAILABLE"))
            return False
        parsed = await client.call_capability("youtube_authorization")
        if parsed.is_error:
            echo(_line("YOUTUBE ACCESS", f"FAIL ({parsed.text or 'provider error'})"))
            return False
        echo(_line("YOUTUBE ACCESS", "AUTHORIZATION_STARTED_OR_ALREADY_VALID"))
        if parsed.text:
            echo(parsed.text)
        elif parsed.data is not None:
            echo(str(parsed.data))
        echo("")
        echo("Complete any authorization URL shown above, then run make vidiq-doctor.")
        return True
    finally:
        await client.close()


@click.command(name="vidiq-doctor")
def vidiq_doctor():
    """Diagnose the vidIQ MCP integration without spending credits."""
    click.echo("vidIQ MCP Doctor")
    click.echo("=" * 50)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        ok = loop.run_until_complete(_vidiq_doctor())
    except Exception as exc:
        click.echo(_line("VIDIQ MCP", f"FAIL ({exc})"))
        sys.exit(1)
    finally:
        loop.close()
    sys.exit(0 if ok else 1)


async def _vidiq_doctor(echo=click.echo) -> bool:
    settings = VidIQSettings()
    echo(_line("ENDPOINT", settings.mcp_url))

    client = build_vidiq_client(settings=settings)
    try:
        await client.connect()
    except (VidIQAuthRequiredError, VidIQMcpAuthError):
        echo(_line("AUTH", "AUTH_REQUIRED"))
        echo("")
        echo("Run: make vidiq-auth")
        return False
    except VidIQMcpDependencyError as exc:
        echo(_line("VIDIQ MCP", f"FAIL ({exc})"))
        return False

    ok = True
    try:
        echo(_line("AUTH", "PASS"))
        tools = await client.list_tools()
        caps = client.capabilities()
        echo(_line("TOOL DISCOVERY", "PASS" if tools else "FAIL"))
        ok = ok and bool(tools)

        balance_value = "UNKNOWN"
        if caps.is_available("balance"):
            try:
                parsed = await client.call_capability("balance")
                value = extract_balance(parsed)
                balance_value = str(value) if value is not None else "UNKNOWN"
            except Exception as exc:
                balance_value = f"UNKNOWN ({exc})"
        echo(_line("BALANCE", balance_value))

        channel_match = "UNKNOWN"
        channels_status = "UNAVAILABLE"
        if caps.is_available("user_channels"):
            try:
                parsed = await client.call_capability("user_channels")
                channels_status = "PASS" if not parsed.is_error else "FAIL"
                blob = (parsed.text or "") + str(parsed.data or "")
                channel_match = "PASS" if settings.expected_channel_id in blob else "FAIL"
            except Exception:
                channels_status = "FAIL"
                ok = False
        echo(_line("USER CHANNELS", channels_status))
        echo(_line("EXPECTED CHANNEL", settings.expected_channel_id))
        echo(_line("CHANNEL MATCH", channel_match))
        echo("")

        matrix = caps.matrix()
        labels = {
            "video_watch": "VIDEO WATCH",
            "transcript": "TRANSCRIPT",
            "keyword_research": "KEYWORD RESEARCH",
            "trending_videos": "TRENDING",
            "outliers": "OUTLIERS",
            "similar_videos": "SIMILAR VIDEOS",
            "similar_thumbnails": "SIMILAR THUMBNAILS",
            "analytics": "ANALYTICS",
            "job_poll": "JOB POLL",
        }
        for capability, label in labels.items():
            echo(_line(label, matrix.get(capability, "UNAVAILABLE")))

        schema_targets = _schema_debug_targets()
        if schema_targets:
            echo("")
            echo("SCHEMAS")
            echo("-" * 50)
            for tool in tools:
                if tool.name not in schema_targets:
                    continue
                echo(_line(tool.name, str(tool.input_schema or {})))

        echo("")
        echo(_line("TOOLS FOUND", ", ".join(t.name for t in tools) or "NONE"))
        echo(_line("VIDIQ MCP", "PASS" if ok else "FAIL"))
        return ok
    finally:
        await client.close()


@click.command(name="doctor")
def doctor():
    """Consolidated system doctor (no paid calls)."""
    from src.interfaces.cli import main as cli_main

    click.echo("System Doctor")
    click.echo("=" * 50)

    checks = {
        "PYTHON": cli_main.check_python(),
        "FFMPEG": cli_main.check_ffmpeg(),
        "FFPROBE": cli_main.check_ffprobe(),
        "POSTGRES": cli_main.check_postgres(),
        "REDIS": cli_main.check_redis(),
        "WORKER": cli_main.check_worker(),
        "SECRET PROVIDER": cli_main.check_secret_provider(),
        "STORAGE": cli_main.check_storage(),
    }
    failed = False
    for name, status in checks.items():
        click.echo(_line(name, "PASS" if status else "FAIL"))
        failed = failed or not status

    from src.interfaces.cli.auth_doctor import local_auth_status

    try:
        auth = local_auth_status()
        oauth_status = str(auth.get("status") or "DIAGNOSTIC_FAILED")
    except Exception:
        oauth_status = "DIAGNOSTIC_FAILED"
    click.echo(_line("YOUTUBE OAUTH", f"{oauth_status} (local-only; not authenticated)"))
    oauth_local_present = oauth_status == "LOCAL_PRESENT_NOT_AUTHENTICATED"

    studio_ok = cli_main.check_studio_browser()
    click.echo(
        _line(
            "STUDIO BROWSER (UIA)",
            "PASS" if studio_ok else "WARN (no Edge/Studio window reachable)",
        )
    )

    click.echo("")
    click.echo("AI / IMAGE PROVIDERS")
    click.echo("-" * 50)
    try:
        from src.infrastructure.ai.registry import ProviderRegistry

        registry = ProviderRegistry(cli_main.get_secret_provider())
        descriptions = asyncio.run(registry.describe())
        for d in descriptions:
            provider_status = (
                "ENABLED" if d["enabled"] else ("NO_KEY" if not d["key_present"] else "NO_SDK")
            )
            model = f" model={d['model']}" if d["model"] else ""
            click.echo(_line(f"{d['name']}/{d['kind']}", f"{provider_status}{model}"))
    except Exception as exc:
        click.echo(_line("AI PROVIDERS", f"FAIL ({exc})"))

    click.echo("")
    click.echo("THUMBNAIL STUDIO")
    click.echo("-" * 50)
    import shutil as _shutil

    fonts_dir = Path("assets/fonts")
    fonts_ok = fonts_dir.is_dir() and any(fonts_dir.glob("*.ttf"))
    click.echo(_line("DISPLAY FONTS", "PASS" if fonts_ok else "FALLBACK (DejaVu)"))
    badges_ok = Path("assets/branding/badge_no_ps5.png").exists()
    click.echo(
        _line("BADGE ASSETS", "PASS" if badges_ok else "MISSING (run scripts/make_badges.py)")
    )
    ytdlp_ok = _shutil.which(os.getenv("YTDLP_BIN", "yt-dlp")) is not None
    node_ok = _shutil.which("node") is not None
    click.echo(_line("YT-DLP", "PASS" if ytdlp_ok else "MISSING"))
    click.echo(_line("NODE (yt-dlp JS runtime)", "PASS" if node_ok else "MISSING"))
    try:
        import rembg  # noqa: F401

        rembg_ok = True
    except ImportError:
        rembg_ok = False
    click.echo(_line("REMBG (cutout)", "PASS" if rembg_ok else "NOT INSTALLED (optional)"))
    cleanup_on = os.getenv("STORAGE_CLEANUP_AFTER_PUBLISH", "true").strip().lower() not in (
        "0",
        "false",
        "no",
    )
    click.echo(_line("STORAGE CLEANUP", "ENABLED" if cleanup_on else "DISABLED"))

    click.echo("")
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        vidiq_ok = loop.run_until_complete(_vidiq_doctor())
    except Exception as exc:
        click.echo(_line("VIDIQ MCP", f"FAIL ({exc})"))
        vidiq_ok = False
    finally:
        loop.close()

    click.echo("")
    if failed:
        click.echo(_line("DOCTOR", "FAIL"))
        sys.exit(1)
    if not vidiq_ok or not oauth_local_present:
        click.echo(_line("DOCTOR", "WARN"))
        sys.exit(0)
    click.echo(_line("DOCTOR", "PASS"))


@click.command(name="analysis-status")
@click.argument("video_id")
def analysis_status(video_id: str):
    """Show the latest AnalysisRun for a video."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        info = loop.run_until_complete(_resolve_video(video_id))
    except Exception as exc:
        click.echo(f"✗ {exc}", err=True)
        sys.exit(1)
    finally:
        loop.close()
    _print_analysis_status(info)


def _print_analysis_status(info: dict) -> None:
    store = AnalysisRunStore()
    run = store.latest(info["youtube_video_id"])
    click.echo(_line("VIDEO_ID", info["youtube_video_id"]))
    click.echo(_line("INTERNAL_ID", info["internal_video_id"]))
    if run is None:
        click.echo(_line("RUN_ID", "NONE"))
        click.echo(_line("STATUS", "NO_ANALYSIS"))
        return
    click.echo(_line("RUN_ID", run.run_id))
    click.echo(_line("SOURCE", run.source))
    click.echo(_line("STATUS", run.status))
    for section in (
        "VIDEO_WATCH",
        "TRANSCRIPT",
        "ANALYTICS",
        "KEYWORD_RESEARCH",
        "TRENDING_VIDEOS",
        "OUTLIERS",
        "SIMILAR_VIDEOS",
        "SIMILAR_THUMBNAILS",
    ):
        value = run.sections.get(section, "UNKNOWN")
        click.echo(_line(section, str(value)))
    click.echo(_line("EVIDENCE", run.evidence_path or "NONE"))
    click.echo(_line("CREDITS_USED", str(run.credits_used)))
    click.echo(_line("BLOCKER", run.blocker or "NONE"))
    if run.error:
        click.echo(_line("ERROR", run.error))


async def _resolve_video(video_id: str) -> dict:
    """Resolve a YouTube ID or internal UUID to both identifiers + source."""
    from uuid import UUID

    from src.infrastructure.persistence.database import get_db_context
    from src.infrastructure.persistence.repositories.video_repository_impl import (
        VideoRepositoryImpl,
    )

    async with get_db_context() as session:
        repo = VideoRepositoryImpl(session)
        video = None
        try:
            video = await repo.find_by_id(UUID(video_id))
        except ValueError:
            video = await repo.find_by_youtube_id(video_id)
        if video is None:
            raise click.ClickException(f"Video not found: {video_id}")
        source = (video.source or "").lower()
        privacy = getattr(video, "privacy_status", None) or (
            "private" if source == "youtube_private" else None
        )
        if privacy is None and video.youtube_video_id:
            try:
                from src.application.services.optimization_flow import fetch_video_details

                details = await fetch_video_details(video.youtube_video_id)
                privacy = details.get("privacy_status")
            except Exception:
                privacy = None
        if (privacy or "").lower() == "private" and source == "youtube":
            source = "youtube_private"
        return {
            "youtube_video_id": video.youtube_video_id,
            "internal_video_id": str(video.id.value),
            "source": source,
            "private": (privacy or "").lower() == "private" or source == "youtube_private",
            "title": video.title.value if video.title else "",
        }


def _credits_authorized() -> bool:
    return os.getenv("VIDIQ_CREDITS", "").strip() in {"1", "true", "yes"}


def _paid_retry_authorized() -> bool:
    """Return the operator's explicit authorization for one paid resubmission.

    This value is copied into the durable Dramatiq message. Reading the
    worker's environment would be incorrect because the CLI and worker are
    separate processes and may run on separate hosts.
    """
    return os.getenv("VIDIQ_RETRY_PAID_JOB", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


@click.command(name="analyze-wait")
@click.argument("video_id")
@click.option("--timeout", default=lambda: float(os.getenv("ANALYZE_TIMEOUT", "1800")), type=float)
def analyze_wait(video_id: str, timeout: float):
    """Analyze a video and wait for a terminal state."""
    click.echo("Video Analysis Pipeline")
    click.echo("=" * 50)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        run_info = loop.run_until_complete(_queue_analysis_async(video_id))
    finally:
        loop.close()
    if run_info is None:
        sys.exit(1)
    status = _wait_for_run(run_info["youtube_video_id"], run_info["run_id"], timeout)
    _print_analysis_status(run_info["video"])
    if status == "FAILED":
        sys.exit(1)
    if status is None:
        click.echo(_line("STATUS", f"TIMEOUT after {timeout}s (still running)"))
        sys.exit(1)


@click.command(name="analyze-async")
@click.argument("video_id")
def analyze_async(video_id: str):
    """Queue analysis without waiting (legacy behavior)."""
    click.echo("Video Analysis Pipeline (async)")
    click.echo("=" * 50)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        run_info = loop.run_until_complete(_queue_analysis_async(video_id))
    finally:
        loop.close()
    if run_info is None:
        sys.exit(1)
    click.echo(_line("RUN_ID", run_info["run_id"]))
    click.echo(_line("STATUS", "QUEUED"))


async def _queue_analysis_async(video_id: str) -> dict | None:
    try:
        info = await _resolve_video(video_id)
    except Exception as exc:
        click.echo(f"✗ {exc}", err=True)
        return None

    if info["source"] in {"local_file", "ps5_master", "local", "file"}:
        from src.interfaces.cli.tasks import analyze_video_task

        message = analyze_video_task.send(info["internal_video_id"])
        click.echo(f"✓ Local analysis queued (task {message.message_id})")
        return None

    from src.interfaces.cli.tasks import vidiq_analysis_task

    store = AnalysisRunStore()
    run = store.create(info["youtube_video_id"], info["internal_video_id"], info["source"])
    vidiq_analysis_task.send(
        info["youtube_video_id"],
        info["internal_video_id"],
        info["source"],
        run.run_id,
        _credits_authorized(),
        info["private"],
        _paid_retry_authorized(),
    )
    click.echo(f"✓ vidIQ analysis queued (run {run.run_id})")
    return {"run_id": run.run_id, "youtube_video_id": info["youtube_video_id"], "video": info}


def _queue_analysis(video_id: str) -> dict | None:
    """Synchronous wrapper for tests; calls the async version."""
    import asyncio

    return asyncio.run(_queue_analysis_async(video_id))


def _wait_for_run(youtube_video_id: str, run_id: str, timeout: float) -> str | None:
    """Poll for run completion or blocking.

    Returns status if run reaches terminal state, None if timeout.
    Terminal states are COMPLETED, FAILED, or BLOCKED.
    """
    store = AnalysisRunStore()
    deadline = time.monotonic() + timeout
    poll_interval = 2  # Check every 2 seconds for faster blocker detection

    while time.monotonic() < deadline:
        run = store.get(youtube_video_id, run_id)
        if run is not None:
            if run.is_terminal:
                return run.status
            # Log progress
            if run.status == "RUNNING":
                click.echo(f"  … polling {run_id} ({int(deadline - time.monotonic())}s remaining)")
        time.sleep(poll_interval)
    return None


@click.command(name="process")
@click.argument("video_id")
@click.option("--timeout", default=lambda: float(os.getenv("ANALYZE_TIMEOUT", "1800")), type=float)
def process(video_id: str, timeout: float):
    """Full read-only processing pipeline; stops at READY_FOR_REVIEW.

    Never executes approve/publish/apply-metadata/apply-thumbnail or any
    other remote write.
    """
    click.echo("Video Processing Pipeline")
    click.echo("=" * 50)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        try:
            info = loop.run_until_complete(_resolve_video(video_id))
        except Exception as exc:
            click.echo(f"✗ {exc}", err=True)
            sys.exit(1)

        click.echo(_line("VIDEO_ID", info["youtube_video_id"]))
        click.echo(_line("INTERNAL_ID", info["internal_video_id"]))
        click.echo(_line("SOURCE", info["source"]))
        click.echo(_line("CREDITS AUTHORIZED", "YES" if _credits_authorized() else "NO"))
        click.echo("")

        store = AnalysisRunStore()
        max_age_hours = float(os.getenv("VIDIQ_ANALYSIS_MAX_AGE_HOURS", "72"))
        run = store.latest(info["youtube_video_id"])
        fresh = (
            run is not None
            and run.status == "COMPLETED"
            and _is_fresh(run.updated_at, max_age_hours)
        )

        if not fresh:
            queued = loop.run_until_complete(_queue_analysis_async(video_id))
            if queued is None:
                click.echo(_line("STATUS", "FAILED"))
                sys.exit(1)
            status = _wait_for_run(info["youtube_video_id"], queued["run_id"], timeout)
            if status is None:
                click.echo(_line("STATUS", f"TIMEOUT after {timeout}s"))
                sys.exit(1)
            run = store.get(info["youtube_video_id"], queued["run_id"])

        assert run is not None
        click.echo(_line("RUN_ID", run.run_id))
        click.echo(_line("ANALYSIS STATUS", run.status))

        if run.status == "BLOCKED":
            click.echo(_line("STATUS", "BLOCKED"))
            click.echo(_line("BLOCKER", run.blocker or "UNKNOWN"))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            if run.blocker == "VIDIQ_CREDIT_APPROVAL_REQUIRED":
                click.echo("")
                click.echo("To authorize credits for one execution:")
                click.echo(f"  make process VIDEO_ID={info['youtube_video_id']} VIDIQ_CREDITS=1")
            sys.exit(0)
        if run.status != "COMPLETED":
            click.echo(_line("STATUS", run.status))
            click.echo(_line("BLOCKER", run.blocker or "NONE"))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            sys.exit(1)

        # Evidence must belong to this exact video before optimize-max runs.
        if run.youtube_video_id != info["youtube_video_id"] or not run.evidence_path:
            click.echo(_line("EVIDENCE", "MISMATCH"))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            sys.exit(1)

        click.echo(_line("EVIDENCE", run.evidence_path))

        if run.sections.get("VIDEO_WATCH") != "AVAILABLE":
            click.echo(_line("VIDEO_WATCH", run.sections.get("VIDEO_WATCH", "UNAVAILABLE")))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            sys.exit(0)

        try:
            from src.application.services.optimization_flow import fetch_video_details
            from src.application.use_cases.youtube_max_optimizer import (
                EvidenceValidationError,
                YouTubeMaxOptimizer,
            )

            youtube_data = None
            try:
                youtube_data = loop.run_until_complete(
                    fetch_video_details(info["youtube_video_id"])
                )
            except Exception:
                youtube_data = None
            report = YouTubeMaxOptimizer().build_report(info["youtube_video_id"], youtube_data)
            click.echo(report)
            click.echo(_line("OPTIMIZE-MAX", "PASS"))
        except EvidenceValidationError as exc:
            click.echo(_line("OPTIMIZE-MAX", f"BLOCKED ({exc})"))
            click.echo(_line("STATUS", "BLOCKED"))
            click.echo(_line("BLOCKER", "VIDEO_WATCH_MISMATCH"))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            sys.exit(0)
        except Exception as exc:
            click.echo(_line("OPTIMIZE-MAX", f"FAIL ({exc})"))
            click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
            sys.exit(1)

        click.echo(_line("CREDITS_USED", str(run.credits_used)))
        click.echo(_line("STATUS", "READY_FOR_REVIEW"))
        click.echo(_line("REMOTE_WRITE", "NOT_EXECUTED"))
    finally:
        loop.close()


def _is_fresh(updated_at: str, max_age_hours: float) -> bool:
    from datetime import UTC, datetime

    try:
        stamp = datetime.fromisoformat(updated_at)
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return (datetime.now(UTC) - stamp).total_seconds() <= max_age_hours * 3600


def register(cli_group: click.Group) -> None:
    cli_group.add_command(vidiq_auth)
    cli_group.add_command(vidiq_youtube_auth)
    cli_group.add_command(vidiq_doctor)
    cli_group.add_command(doctor)
    cli_group.add_command(analysis_status)
    cli_group.add_command(analyze_wait)
    cli_group.add_command(analyze_async)
    cli_group.add_command(process)
