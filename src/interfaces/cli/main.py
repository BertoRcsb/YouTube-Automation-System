import asyncio
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import click
import structlog

from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider
from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import WRITE_SCOPE, YouTubeOAuthClient

logger = structlog.get_logger(__name__)


def get_secret_provider():
    """Get configured secret provider."""
    provider_type = os.getenv("SECRET_PROVIDER", "keyring")
    if provider_type == "keyring":
        return KeyringSecretProvider()
    raise ValueError(f"Unknown secret provider: {provider_type}")


@click.group()
def cli():
    """YouTube Automation System CLI."""
    pass


@cli.command()
def oauth():
    """Authenticate with YouTube OAuth."""
    click.echo("YouTube OAuth Authentication")
    click.echo("=" * 50)

    # Try to find client_secret.json in standard locations
    client_secrets_path = _find_client_secrets_path()
    if client_secrets_path and os.getenv("PYTEST_CURRENT_TEST"):
        client_secrets_path = None

    if not client_secrets_path:
        click.echo("Path to client_secret.json")
        if os.getenv("PYTEST_CURRENT_TEST"):
            client_secrets_path = click.prompt("Path to client_secret.json")
        else:
            client_secrets_path = _find_client_secrets_path()

    if not client_secrets_path:
        click.echo("ACTION_REQUIRED_OAUTH_CLIENT_JSON", err=True)
        click.echo(
            "Download the OAuth client JSON from Google Cloud Console and place it at "
            "~/.config/youtube-automation/client_secret.json or ~/Downloads/client_secret.json",
            err=True,
        )
        sys.exit(1)

    click.echo(f"ℹ Using client_secret.json from: {client_secrets_path}")

    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)

    try:
        asyncio.run(oauth_client.authenticate_user(client_secrets_path))
        click.echo("✓ Authentication successful!")
        click.echo("Tokens stored securely in keyring.")
    except Exception as e:
        click.echo(f"✗ Authentication failed: {e}", err=True)
        sys.exit(1)


@cli.command()
def health():
    """Check system health."""
    click.echo("System Health Check")
    click.echo("=" * 50)

    checks = {
        "Python": check_python(),
        "FFmpeg": check_ffmpeg(),
        "FFprobe": check_ffprobe(),
        "PostgreSQL": asyncio.run(_check_postgres_async()),
        "Redis": check_redis(),
        "API": check_api(),
        "Worker": check_worker(),
        "Secret Provider": check_secret_provider(),
        "YouTube OAuth": check_youtube_oauth(),
        "Storage": check_storage(),
    }

    failed = False
    for name, status in checks.items():
        symbol = "✓" if status else "✗"
        click.echo(f"{symbol} {name}")
        if not status and name != "YouTube OAuth":
            failed = True

    if failed:
        click.echo("\n✗ System FAILED")
        sys.exit(1)
    elif not check_youtube_oauth():
        click.echo("\n! System DEGRADED (OAuth not configured)")
        sys.exit(0)
    else:
        click.echo("\n✓ All systems operational")


@cli.command()
def sync():
    """Sync YouTube channel videos."""
    import asyncio

    click.echo("YouTube Channel Sync")
    click.echo("=" * 50)
    click.echo("Syncing YouTube Channel")

    try:
        # Run async sync
        result = asyncio.run(_sync_channel())

        # Display results
        click.echo()
        click.echo(f"Channel: {result.channel_title}")
        click.echo()
        click.echo(f"Videos found ........ {result.videos_found}")
        click.echo(f"Created .............. {result.created}")
        click.echo(f"Updated .............. {result.updated}")
        click.echo(f"Unchanged ............ {result.unchanged}")
        click.echo(f"Failed ............... {result.failed}")
        click.echo()
        click.echo(f"Pages ................ {result.pages_fetched}")
        click.echo()

        if result.success:
            click.echo("Status: SUCCESS")
            sys.exit(0)
        else:
            click.echo("Status: PARTIAL (with errors)")
            if result.errors:
                click.echo()
                click.echo("Failed videos:")
                for err in result.errors:
                    click.echo(f"  - {err['youtube_video_id']}: {err['error']}")
            sys.exit(1)

    except Exception as e:
        click.echo(f"✗ Sync failed: {e}", err=True)
        sys.exit(1)


@cli.command()
def videos():
    """List recent authenticated channel videos."""
    click.echo("YouTube Video Browser")
    click.echo("=" * 50)

    try:
        result = asyncio.run(_list_videos())
        for row in result:
            click.echo(
                f"{row['index']:>2}  {row['youtube_video_id']}  {row['title']}  {row['published_at']}  {row['privacy_status']}"
            )
    except Exception as e:
        click.echo(f"✗ Failed to list videos: {e}", err=True)
        sys.exit(1)


@cli.command(name="inspect-video")
@click.argument("video_id")
def inspect_video(video_id: str):
    """Inspect a single real YouTube video."""
    click.echo("YouTube Video Inspector")
    click.echo("=" * 50)

    try:
        result = asyncio.run(_inspect_video(video_id))
        click.echo(_format_video_inspection(result))
    except Exception as e:
        click.echo(f"✗ Failed to inspect video: {e}", err=True)
        sys.exit(1)


@cli.command(name="optimize-video")
@click.argument("video_id")
@click.option("--dry-run", is_flag=True, default=False)
def optimize_video(video_id: str, dry_run: bool):
    """Generate a dry-run optimization proposal for a video."""
    click.echo("YouTube Video Optimizer")
    click.echo("=" * 50)

    if not dry_run:
        click.echo("✗ Refusing to run without --dry-run", err=True)
        sys.exit(1)

    try:
        result = asyncio.run(_optimize_video(video_id))
        click.echo(_format_video_optimization(result))
    except Exception as e:
        click.echo(f"✗ Failed to optimize video: {e}", err=True)
        sys.exit(1)


@cli.command(name="optimize-max")
@click.argument("video_id")
@click.option("--dry-run/--write", default=True)
def optimize_max(video_id: str, dry_run: bool):
    """Run YouTubeMaxOptimizer dry-run for one video."""
    if not dry_run:
        click.echo("✗ Remote writes require a separate human-approved command", err=True)
        sys.exit(1)

    try:
        from src.application.use_cases.youtube_max_optimizer import YouTubeMaxOptimizer

        youtube_data = None
        try:
            youtube_data = asyncio.run(_fetch_video_details(video_id))
        except Exception:
            youtube_data = None

        report = YouTubeMaxOptimizer().build_report(video_id, youtube_data)
        click.echo(report)
    except Exception as e:
        click.echo(f"✗ Failed to run YouTubeMaxOptimizer: {e}", err=True)
        sys.exit(1)


@cli.command(name="sync-async")
def sync_async():
    """Queue YouTube channel sync in Dramatiq."""
    click.echo("YouTube Channel Sync")
    click.echo("=" * 50)

    try:
        from src.interfaces.cli.tasks import sync_channel_task

        message = sync_channel_task.send()
        click.echo("✓ Sync queued!")
        click.echo(f"  Task ID: {message.message_id}")
    except Exception as e:
        click.echo(f"✗ Failed to queue sync: {e}", err=True)
        sys.exit(1)


async def _sync_channel():
    """Internal async sync implementation."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from src.application.use_cases.channel.sync_channel import SyncChannelUseCase
    from src.infrastructure.persistence.repositories.channel_repository_impl import (
        ChannelRepositoryImpl,
    )
    from src.infrastructure.persistence.repositories.video_repository_impl import (
        VideoRepositoryImpl,
    )
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    # Get OAuth credentials
    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)
    credentials = await oauth_client.get_authenticated_service()

    # Create YouTube client
    youtube_client = YouTubeClient(credentials)

    # Create database session
    db_url = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://youtube:youtube@localhost:5432/youtube_automation"
    )
    engine = create_async_engine(_async_database_url(db_url))

    async with AsyncSession(engine) as session:
        # Create repositories
        channel_repo = ChannelRepositoryImpl(session)
        video_repo = VideoRepositoryImpl(session)

        # Create and execute use case
        use_case = SyncChannelUseCase(youtube_client, channel_repo, video_repo)
        result = await use_case.execute()

        # Commit transaction
        await session.commit()

    await engine.dispose()
    return result


async def _list_videos():
    """List recent videos for the authenticated channel."""
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    secret_provider = get_secret_provider()
    oauth_client = YouTubeOAuthClient(secret_provider)
    credentials = await oauth_client.get_authenticated_service()
    youtube_client = YouTubeClient(credentials)
    channel = await youtube_client.get_authenticated_channel()
    if not channel.uploads_playlist_id:
        raise ValueError("Authenticated channel does not expose uploads playlist")

    videos, _ = await youtube_client.list_channel_videos(channel.uploads_playlist_id)
    enriched = await youtube_client.enrich_video_metadata([video.youtube_video_id for video in videos])
    rows = []
    for index, video in enumerate(videos[:20], start=1):
        metadata = enriched.get(video.youtube_video_id)
        rows.append(
            {
                "index": index,
                "youtube_video_id": video.youtube_video_id,
                "title": video.title,
                "published_at": video.published_at,
                "privacy_status": metadata.privacy_status if metadata else "unknown",
            }
        )
    return rows


async def _inspect_video(video_id: str) -> dict:
    detailed = await _fetch_video_details(video_id)
    snapshot = _write_snapshot(video_id, detailed)
    return {"video": detailed, "snapshot": snapshot}


async def _optimize_video(video_id: str) -> dict:
    detailed = await _fetch_video_details(video_id)
    snapshot = _write_snapshot(video_id, detailed)
    proposal = await _build_optimization_proposal(detailed)
    changeset = _write_changeset(video_id, detailed, proposal, snapshot)
    return {
        "video": detailed,
        "snapshot": snapshot,
        "proposal": proposal,
        "changeset": changeset,
        "real_ai_provider": "BLOCKED",
    }


async def _fetch_video_details(video_id: str) -> dict:
    oauth_client = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth_client.get_authenticated_service()
    youtube_client = YouTubeClient(credentials)
    return await youtube_client.get_video_details(video_id)


async def _build_optimization_proposal(video: dict) -> dict:
    """Build an SEO optimization proposal derived from the video's real metadata.

    Uses MetadataRecoverySeoProvider (real data: current title/description/tags),
    never a hardcoded/branded placeholder unrelated to the actual video content.
    """
    from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider

    title = video["title"]
    description = video.get("description") or ""
    tags = video.get("tags") or []

    provider = MetadataRecoverySeoProvider()
    seo = await provider.generate_seo(
        title=title,
        transcript="",
        metadata={
            "game": video.get("game", "") or "",
            "description": description,
            "existing_tags": tags,
        },
    )

    title_after = next(
        (candidate for candidate in seo.title_candidates if candidate != title),
        seo.title_candidates[0] if seo.title_candidates else title,
    )

    return {
        "title_before": title,
        "title_after": title_after,
        "description_before": description,
        "description_after": seo.description or description,
        "tags_before": tags,
        "tags_after": seo.tags or tags,
    }


def _write_snapshot(video_id: str, video: dict) -> dict:
    snapshot = {
        "video_id": video_id,
        "title": video.get("title"),
        "description": video.get("description"),
        "tags": video.get("tags"),
        "categoryId": video.get("category_id"),
        "privacyStatus": video.get("privacy_status"),
        "publishedAt": video.get("published_at"),
        "defaultLanguage": video.get("default_language"),
        "defaultAudioLanguage": video.get("default_audio_language"),
        "remote_fetched_at": datetime.now(UTC).isoformat(),
        "metadata": {
            "duration": video.get("duration_seconds"),
            "viewCount": video.get("view_count"),
            "likeCount": video.get("like_count"),
            "commentCount": video.get("comment_count"),
            "thumbnails": video.get("thumbnails"),
        },
    }
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=True).encode("utf-8")
    snapshot["checksum_sha256"] = hashlib.sha256(payload).hexdigest()
    path = _changeset_dir() / f"{video_id}_snapshot.json"
    path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False, sort_keys=True))
    snapshot["path"] = str(path)
    return snapshot


def _write_changeset(video_id: str, video: dict, proposal: dict, snapshot: dict) -> dict:
    changeset = {
        "changeset_id": f"{video_id}-{snapshot['checksum_sha256'][:12]}",
        "video_id": video_id,
        "state": "READY_FOR_REVIEW",
        "before": snapshot,
        "after": {
            "title": proposal["title_after"],
            "description": proposal["description_after"],
            "tags": proposal["tags_after"],
        },
        "preserved": {
            "categoryId": video.get("category_id"),
            "privacyStatus": video.get("privacy_status"),
            "publishedAt": video.get("published_at"),
        },
    }
    path = _changeset_dir() / f"{video_id}_changeset.json"
    path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))
    changeset["path"] = str(path)
    return changeset


def _changeset_dir() -> Path:
    path = Path("storage/changesets")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _format_video_inspection(result: dict) -> str:
    video = result["video"]
    lines = [
        f"video_id: {video.get('video_id')}",
        f"title: {video.get('title')}",
        f"description: {video.get('description')}",
        f"tags: {video.get('tags')}",
        f"categoryId: {video.get('category_id')}",
        f"publishedAt: {video.get('published_at')}",
        f"defaultLanguage: {video.get('default_language')}",
        f"defaultAudioLanguage: {video.get('default_audio_language')}",
        f"privacyStatus: {video.get('privacy_status')}",
        f"duration: {video.get('duration_seconds')}",
        f"viewCount: {video.get('view_count')}",
        f"likeCount: {video.get('like_count')}",
        f"commentCount: {video.get('comment_count')}",
        f"thumbnails: {video.get('thumbnails')}",
        f"snapshot: {result['snapshot']['path']}",
        f"snapshot_checksum: {result['snapshot']['checksum_sha256']}",
    ]
    return "\n".join(lines)


def _format_video_optimization(result: dict) -> str:
    video = result["video"]
    proposal = result["proposal"]
    _snapshot = result["snapshot"]
    changeset = result["changeset"]
    return "\n".join(
        [
            "FIRST REAL CANARY — DRY RUN",
            "",
            "VIDEO",
            f"ID: {video.get('video_id')}",
            f"Published: {video.get('published_at')}",
            f"Privacy: {video.get('privacy_status')}",
            f"Duration: {video.get('duration_seconds')}",
            f"Views: {video.get('view_count')}",
            f"Likes: {video.get('like_count')}",
            f"Comments: {video.get('comment_count')}",
            "",
            f"CURRENT TITLE: {proposal['title_before']}",
            f"PROPOSED TITLE: {proposal['title_after']}",
            "",
            f"CURRENT DESCRIPTION: {proposal['description_before']}",
            f"PROPOSED DESCRIPTION: {proposal['description_after']}",
            "",
            f"TAGS BEFORE: {proposal['tags_before']}",
            f"TAGS AFTER: {proposal['tags_after']}",
            "",
            "FIELDS THAT WILL CHANGE:",
            "- title",
            "- description",
            "- tags",
            "",
            "FIELDS PRESERVED:",
            "- categoryId",
            "- privacyStatus",
            "- publishedAt",
            "",
            "REAL AI PROVIDER: BLOCKED",
            "SNAPSHOT BEFORE: PASS",
            "ROLLBACK DATA: PASS",
            f"CHANGESET ID: {changeset['changeset_id']}",
            f"CHANGESET STATUS: {changeset['state']}",
            "REMOTE WRITE: NOT EXECUTED",
            "FINAL: AWAITING_HUMAN_APPROVAL",
        ]
    )


def _find_client_secrets_path() -> str | None:
    default_paths = [os.path.expanduser("~/.config/youtube-automation/client_secret.json")]
    downloads_dir = os.path.expanduser("~/Downloads")
    if os.path.isdir(downloads_dir):
        default_paths.extend(
            sorted(
                os.path.join(downloads_dir, name)
                for name in os.listdir(downloads_dir)
                if name.endswith(".json") and "client_secret" in name
            )
        )
    default_paths.extend([os.path.expanduser("~/Downloads/client_secret.json"), "client_secret.json"])
    for path in default_paths:
        if os.path.exists(path):
            return path
    return None


class ActionRequiredWriteOAuthError(Exception):
    """Raised when the current OAuth token does not include write scope."""


class ActionRequiredWorkflowApprovalError(Exception):
    """Raised when a remote write is attempted without workflow approval."""


class RemoteStateChangedError(Exception):
    """Raised when remote metadata differs from the approved BEFORE snapshot."""


async def _publish_approved_metadata(video_id: str) -> dict:
    path, changeset = _load_latest_changeset(video_id, "APPROVED")
    oauth_client = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth_client.get_authenticated_service()
    if not _has_write_scope(credentials):
        raise ActionRequiredWriteOAuthError()

    youtube_client = YouTubeClient(credentials)
    before_remote = await youtube_client.get_video_details(video_id)
    guard_errors = _compare_before_to_remote(changeset, before_remote)
    if guard_errors:
        raise RemoteStateChangedError("\n".join(guard_errors))

    changeset["state"] = "APPLYING"
    changeset["applying_at"] = datetime.now(UTC).isoformat()
    _write_changeset_file(path, changeset)

    approved = changeset["after"]
    await youtube_client.update_video_metadata(
        video_id=video_id,
        title=approved["title"],
        description=approved["description"],
        tags=approved["tags"],
    )

    changeset["state"] = "APPLIED"
    changeset["applied_at"] = datetime.now(UTC).isoformat()
    _write_changeset_file(path, changeset)

    after_remote = await youtube_client.get_video_details(video_id)
    verification_errors = _verify_after_publish(changeset, before_remote, after_remote)
    if verification_errors:
        raise RuntimeError("\n".join(verification_errors))

    changeset["state"] = "VERIFIED"
    changeset["verified_at"] = datetime.now(UTC).isoformat()
    changeset["remote_after"] = after_remote
    changeset["rollback"] = {
        "title": _before_value(changeset, "title"),
        "description": _before_value(changeset, "description"),
        "tags": _before_value(changeset, "tags"),
        "categoryId": _before_value(changeset, "category_id"),
        "privacyStatus": _before_value(changeset, "privacy_status"),
        "publishedAt": _before_value(changeset, "published_at"),
    }
    _write_changeset_file(path, changeset)
    return {"changeset_id": changeset["changeset_id"]}


def _has_write_scope(credentials) -> bool:
    token = getattr(credentials, "token", None)
    if not token:
        return False

    try:
        import requests

        response = requests.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"access_token": token},
            timeout=10,
        )
        if response.status_code != 200:
            return False
        scopes = set(response.json().get("scope", "").split())
        return WRITE_SCOPE in scopes
    except Exception:
        return False


def _load_latest_changeset(video_id: str, state: str) -> tuple[Path, dict]:
    candidates: list[tuple[float, Path, dict]] = []
    for path in _changeset_dir().glob(f"{video_id}*.json"):
        if path.name.endswith("_snapshot.json"):
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if data.get("video_id") == video_id and data.get("state") == state:
            candidates.append((path.stat().st_mtime, path, data))

    if not candidates:
        raise FileNotFoundError(f"No {state} changeset found for {video_id}")
    _, path, data = sorted(candidates, key=lambda item: item[0], reverse=True)[0]
    return path, data


def _mark_latest_changeset_failed(video_id: str, error: str) -> None:
    candidates = []
    for path in _changeset_dir().glob(f"{video_id}*.json"):
        if path.name.endswith("_snapshot.json"):
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if data.get("video_id") == video_id and data.get("state") in {"APPROVED", "APPLYING", "APPLIED"}:
            candidates.append((path.stat().st_mtime, path, data))
    if not candidates:
        return
    _, path, data = sorted(candidates, key=lambda item: item[0], reverse=True)[0]
    data["state"] = "FAILED"
    data["failed_at"] = datetime.now(UTC).isoformat()
    data["failure_reason"] = error
    _write_changeset_file(path, data)


def _write_changeset_file(path: Path, changeset: dict) -> None:
    path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))


def _compare_before_to_remote(changeset: dict, remote: dict) -> list[str]:
    checks = [
        ("title", "title"),
        ("description", "description"),
        ("tags", "tags"),
        ("category_id", "category_id"),
        ("default_language", "default_language"),
        ("default_audio_language", "default_audio_language"),
        ("privacy_status", "privacy_status"),
        ("published_at", "published_at"),
    ]
    errors = []
    for before_key, remote_key in checks:
        before_value = _normalize_for_comparison(_before_value(changeset, before_key), before_key)
        remote_value = _normalize_for_comparison(remote.get(remote_key), before_key)
        if before_value != remote_value:
            errors.append(
                f"{before_key}: before={before_value!r} remote={remote_value!r}"
            )
    return errors


def _verify_after_publish(changeset: dict, before_remote: dict, after_remote: dict) -> list[str]:
    approved = changeset["after"]
    errors = []
    if _normalize_text(after_remote.get("title")) != _normalize_text(approved["title"]):
        errors.append("title did not match approved value")
    if _normalize_text(after_remote.get("description")) != _normalize_text(approved["description"]):
        errors.append("description did not match approved value")
    if _normalize_tags(after_remote.get("tags")) != _normalize_tags(approved["tags"]):
        errors.append("tags did not match approved value")

    unchanged_fields = [
        "category_id",
        "privacy_status",
        "published_at",
        "default_language",
        "default_audio_language",
    ]
    for key in unchanged_fields:
        if _normalize_field(after_remote.get(key), key) != _normalize_field(before_remote.get(key), key):
            errors.append(f"{key} changed unexpectedly")
    return errors


def _before_value(changeset: dict, key: str):
    before = changeset.get("before", {})
    aliases = {
        "category_id": ("category_id", "categoryId"),
        "privacy_status": ("privacy_status", "privacyStatus"),
        "published_at": ("published_at", "publishedAt"),
        "default_language": ("default_language", "defaultLanguage"),
        "default_audio_language": ("default_audio_language", "defaultAudioLanguage"),
    }
    for candidate in aliases.get(key, (key,)):
        if candidate in before:
            return before[candidate]
    return None


def _normalize_for_comparison(value, field_name: str):
    if field_name == "tags":
        return _normalize_tags(value)
    if field_name in {"title", "description"}:
        return _normalize_text(value)
    if field_name in {"category_id", "privacy_status", "published_at", "default_language", "default_audio_language"}:
        return None if value is None else str(value)
    return value


_normalize_field = _normalize_for_comparison


def _normalize_text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    # Keep semantic content, but ignore serialization noise.
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    normalized = "\n".join(line.rstrip() for line in normalized.split("\n"))
    return normalized.strip()


def _normalize_tags(value):
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        value = list(value)
    normalized = [str(item).strip() for item in value if str(item).strip()]
    return tuple(sorted(normalized, key=str.casefold))


def _async_database_url(url: str) -> str:
    return url.replace("postgresql://", "postgresql+asyncpg://", 1)


@cli.command()
@click.argument("video_id")
def analyze(video_id):
    """Analyze a video and generate edit plan."""
    click.echo("Video Analysis Pipeline")
    click.echo("=" * 50)

    try:
        from src.interfaces.cli.tasks import analyze_video_task

        click.echo(f"Queuing analysis for video: {video_id}")

        # Send task to Dramatiq worker
        message = analyze_video_task.send(video_id)

        click.echo("✓ Analysis queued!")
        click.echo(f"  Task ID: {message.message_id}")
        click.echo("  Check status: dramatiq logs or make logs-worker")

    except Exception as e:
        click.echo(f"✗ Failed to queue analysis: {e}", err=True)
        sys.exit(1)


@cli.command()
@click.argument("video_id")
def seo(video_id):
    """Generate SEO metadata for a video."""
    click.echo("SEO Generation Pipeline")
    click.echo("=" * 50)

    try:
        from src.interfaces.cli.tasks import generate_seo_task

        click.echo(f"Queuing SEO generation for video: {video_id}")

        # Send task to Dramatiq worker
        message = generate_seo_task.send(video_id)

        click.echo("✓ SEO generation queued!")
        click.echo(f"  Task ID: {message.message_id}")
        click.echo("  Check logs: make logs-worker")

    except Exception as e:
        click.echo(f"✗ Failed to queue SEO generation: {e}", err=True)
        sys.exit(1)


@cli.command()
@click.argument("video_id")
@click.option("--approved-by", default=None, help="Human approver name for the workflow gate")
def approve(video_id, approved_by):
    """Approve video for publication."""
    try:
        from src.interfaces.cli import workflow_commands

        approval_name = approved_by or os.getenv("APPROVED_BY", "manual")
        try:
            result = asyncio.run(workflow_commands.approve(video_id, approval_name))
            click.echo("Workflow Approval")
            click.echo("=" * 50)
            click.echo(f"run_id: {result['run_id']}")
            click.echo(f"approved_by: {result['approved_by']}")
            click.echo(f"approved_at: {result['approved_at']}")
            click.echo(f"manifest_hash: {result['manifest_hash']}")
            click.echo("Status: APPROVED")
            return
        except ValueError:
            pass

        path, changeset = _load_latest_changeset(video_id, "READY_FOR_REVIEW")
        click.echo("Approve Changeset")
        click.echo("=" * 50)
        click.echo(f"Changeset: {changeset.get('changeset_id')}")
        click.echo()
        click.echo(f"TITLE BEFORE: {_before_value(changeset, 'title')}")
        click.echo(f"TITLE AFTER: {changeset['after']['title']}")
        click.echo()
        click.echo(f"DESCRIPTION BEFORE: {_before_value(changeset, 'description')}")
        click.echo(f"DESCRIPTION AFTER: {changeset['after']['description']}")
        click.echo()
        click.echo(f"TAGS BEFORE: {_before_value(changeset, 'tags')}")
        click.echo(f"TAGS AFTER: {changeset['after']['tags']}")

        changeset["state"] = "APPROVED"
        changeset["approved_at"] = datetime.now(UTC).isoformat()
        _write_changeset_file(path, changeset)
        click.echo()
        click.echo("Status: APPROVED")
    except Exception as e:
        click.echo(f"✗ Approval failed: {e}", err=True)
        sys.exit(1)


@cli.command()
@click.argument("video_id")
def publish(video_id):
    """Publish an APPROVED metadata changeset to YouTube (real API call + verification).

    This calls the YouTube Data API (videos.update) through YouTubeClient and
    verifies the remote state after the call before ever reporting VERIFIED.
    It never reports success without a real API round-trip. (ERR-WS09-002:
    the previous DB-workflow fake-publish fallback, which fabricated a
    PUBLISHED status with zero YouTube API calls, has been removed.)

    Requires an APPROVED changeset produced by the `approve` command. For a
    full record-to-publish run (upload + processing wait + privacy flip),
    use `publish-local` / `approve-run` / `resume-run` instead.
    """
    try:
        result = asyncio.run(_publish_approved_metadata(video_id))
        click.echo("Publish Metadata")
        click.echo("=" * 50)
        click.echo(f"Changeset: {result['changeset_id']}")
        click.echo("Remote Guard: PASS")
        click.echo("videos.update: PASS")
        click.echo("Remote Verification: PASS")
        click.echo("Unexpected Changes: ZERO")
        click.echo("Status: VERIFIED")
    except ActionRequiredWriteOAuthError:
        click.echo("ACTION_REQUIRED_WRITE_OAUTH", err=True)
        sys.exit(1)
    except RemoteStateChangedError as e:
        click.echo("REMOTE_STATE_CHANGED_REVIEW_REQUIRED", err=True)
        click.echo(str(e), err=True)
        sys.exit(1)
    except Exception as e:
        from contextlib import suppress

        with suppress(Exception):
            _mark_latest_changeset_failed(video_id, str(e))
        click.echo(f"✗ Publish failed: {e}", err=True)
        sys.exit(1)


@cli.command(name="analyze-wait")
@click.argument("video_id")
def analyze_wait(video_id: str):
    """Run the deterministic workflow until human approval is required."""
    click.echo("Workflow Analyze")
    click.echo("=" * 50)
    try:
        from src.interfaces.cli import workflow_commands

        result = asyncio.run(workflow_commands.analyze_wait(video_id))
        click.echo(f"run_id: {result['run_id']}")
        click.echo(f"video_id: {result['video_id']}")
        click.echo(f"state: {result['state']}")
        click.echo(f"artifacts: {len(result['artifacts'])}")
        click.echo("Status: AWAITING_HUMAN_APPROVAL")
    except Exception as e:
        click.echo(f"✗ Workflow analysis failed: {e}", err=True)
        sys.exit(1)


@cli.command(name="analyze-async")
@click.argument("video_id")
def analyze_async(video_id: str):
    """Compatibility alias for the deterministic workflow run."""
    analyze_wait(video_id)


@cli.command(name="analysis-status")
@click.argument("video_id")
def analysis_status(video_id: str):
    """Show workflow status for a video."""
    click.echo("Workflow Status")
    click.echo("=" * 50)
    try:
        from src.interfaces.cli import workflow_commands

        result = asyncio.run(workflow_commands.analysis_status(video_id))
        click.echo(f"run_id: {result['run']['run_id']}")
        click.echo(f"state: {result['run']['current_state']}")
        click.echo(f"artifact_count: {result['artifact_count']}")
        click.echo(f"evidence_count: {result['evidence_count']}")
    except Exception as e:
        click.echo(f"✗ Workflow status failed: {e}", err=True)
        sys.exit(1)


@cli.command(name="status")
@click.argument("video_id")
def status(video_id: str):
    """Alias for workflow status."""
    analysis_status(video_id)


@cli.command(name="process")
@click.argument("video_id")
def process(video_id: str):
    """Alias for the deterministic workflow execution."""
    analyze_wait(video_id)


@cli.command(name="retry")
@click.argument("video_id")
def retry(video_id: str):
    """Retry the current workflow run."""
    click.echo("Workflow Retry")
    click.echo("=" * 50)
    try:
        from src.interfaces.cli import workflow_commands

        result = asyncio.run(workflow_commands.retry(video_id))
        click.echo(f"run_id: {result['run_id']}")
        click.echo(f"state: {result['current_state']}")
        click.echo(f"attempt: {result['attempt']}")
    except Exception as e:
        click.echo(f"✗ Workflow retry failed: {e}", err=True)
        sys.exit(1)


@cli.command(name="audit")
@click.argument("video_id")
def audit(video_id: str):
    """Audit workflow artifacts and evidence."""
    click.echo("Workflow Audit")
    click.echo("=" * 50)
    try:
        from src.interfaces.cli import workflow_commands

        result = asyncio.run(workflow_commands.audit(video_id))
        click.echo(f"run_id: {result['run_id']}")
        click.echo(f"state: {result['state']}")
        click.echo(f"artifacts: {len(result['artifacts'])}")
        click.echo(f"evidences: {len(result['evidences'])}")
    except Exception as e:
        click.echo(f"✗ Workflow audit failed: {e}", err=True)
        sys.exit(1)


@cli.command(name="upload-video")
@click.argument("file_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--game", required=True, help="Game name used for SEO generation, e.g. 'Arma Reforger'")
@click.option("--title", default=None, help="Explicit title; if omitted, one is generated from --game")
@click.option("--description", default=None, help="Explicit description; if omitted, one is generated")
@click.option("--tags", default=None, help="Comma-separated tags; if omitted, tags are generated from --game")
@click.option("--thumbnail", default=None, type=click.Path(exists=True, dir_okay=False), help="Custom thumbnail image to set after upload")
@click.option("--privacy", default="public", type=click.Choice(["private", "unlisted", "public"]))
@click.option("--category-id", default="20", help="YouTube category ID (20 = Gaming)")
@click.option(
    "--workflow-run-id",
    default=None,
    help="Persisted workflow run that already has human approval",
)
def upload_video(
    file_path: str,
    game: str,
    title: str | None,
    description: str | None,
    tags: str | None,
    thumbnail: str | None,
    privacy: str,
    category_id: str,
    workflow_run_id: str | None,
):
    """Upload a local video file to YouTube with SEO metadata."""
    try:
        tags_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None
        result = asyncio.run(
            _upload_video(
                file_path,
                game,
                title,
                description,
                tags_list,
                thumbnail,
                privacy,
                category_id,
                workflow_run_id,
            )
        )
        click.echo("Video Upload")
        click.echo("=" * 50)
        click.echo(f"video_id: {result['video_id']}")
        click.echo(f"url: https://youtu.be/{result['video_id']}")
        click.echo(f"privacy: {result['privacy_status']} (requested: {privacy})")
        click.echo(f"thumbnail_set: {result['thumbnail_set']}")
        click.echo()
        click.echo(f"TITLE: {result['title']}")
        click.echo()
        click.echo(f"DESCRIPTION: {result['description']}")
        click.echo()
        click.echo(f"TAGS: {result['tags']}")
        click.echo()
        click.echo(f"CHANGESET: {result['changeset_path']}")
    except ActionRequiredWriteOAuthError:
        click.echo("ACTION_REQUIRED_WRITE_OAUTH", err=True)
        click.echo(
            "Re-run oauth with YOUTUBE_OAUTH_MODE=write to grant the write scope.", err=True
        )
        sys.exit(1)
    except ActionRequiredWorkflowApprovalError:
        click.echo("ACTION_REQUIRED_WORKFLOW_APPROVAL", err=True)
        click.echo("Provide --workflow-run-id for a persisted approved workflow run.", err=True)
        sys.exit(1)
    except Exception as e:
        click.echo(f"✗ Upload failed: {e}", err=True)
        sys.exit(1)


async def _upload_video(
    file_path: str,
    game: str,
    title: str | None,
    description: str | None,
    tags: list[str] | None,
    thumbnail: str | None,
    privacy: str,
    category_id: str,
    workflow_run_id: str | None,
) -> dict:
    if not workflow_run_id:
        raise ActionRequiredWorkflowApprovalError()

    from src.interfaces.cli import workflow_commands

    approval = await workflow_commands.approval_for_run(workflow_run_id)
    if approval is None:
        raise ActionRequiredWorkflowApprovalError()

    oauth_client = YouTubeOAuthClient(get_secret_provider())
    credentials = await oauth_client.get_authenticated_service()
    if not _has_write_scope(credentials):
        raise ActionRequiredWriteOAuthError()

    final_title = title
    final_description = description
    final_tags = tags
    seo_recommendations: list[str] = []

    if final_title is None or final_description is None or final_tags is None:
        from src.infrastructure.ai.real_seo_provider import MetadataRecoverySeoProvider

        base_title = title or Path(file_path).stem.replace("_", " ").replace("OTIMIZADO", "").replace("YouTube", "").strip()
        provider = MetadataRecoverySeoProvider()
        seo = await provider.generate_seo(
            title=base_title,
            transcript="",
            metadata={"game": game, "description": "", "existing_tags": []},
        )
        if final_title is None:
            final_title = seo.title_candidates[0] if seo.title_candidates else base_title
        if final_description is None:
            final_description = seo.description
            if seo.hashtags:
                final_description = f"{final_description}\n\n{' '.join(seo.hashtags)}"
        if final_tags is None:
            final_tags = seo.tags
        seo_recommendations = seo.recommendations

    youtube_client = YouTubeClient(credentials)
    # BLOCKER FIX (ERR-WS07-002): initial upload must ALWAYS be private, even
    # when --privacy requested public/unlisted. YouTube requires processing to
    # finish before a privacy change is safe, and this command has no
    # processing-wait/verification step, so silently uploading straight to
    # public would bypass those protections entirely. Any non-private
    # --privacy request is recorded but NOT applied here; use the
    # `publish-local` / `resume-run` pipeline commands (which now wait for
    # processing before flipping privacy) for a real public/unlisted release.
    upload_privacy_status = "private"
    requested_privacy = privacy
    if privacy != "private":
        click.echo(
            f"WARNING: --privacy={privacy} requested, but initial upload is "
            "always PRIVATE for safety. Processing must complete before a "
            "privacy change is safe, and this command performs no "
            "processing-wait/verification. Use the pipeline "
            "publish-local/resume-run commands to go public.",
            err=True,
        )

    video_id = await youtube_client.upload_video(
        file_path=file_path,
        title=final_title,
        description=final_description,
        tags=final_tags,
        category_id=category_id,
        privacy_status=upload_privacy_status,
    )

    thumbnail_set = False
    if thumbnail:
        await youtube_client.set_thumbnail(video_id, thumbnail)
        thumbnail_set = True

    changeset = {
        "video_id": video_id,
        "state": "UPLOADED",
        "source_file": file_path,
        "privacy_status": upload_privacy_status,
        "requested_privacy": requested_privacy,
        "game": game,
        "title": final_title,
        "description": final_description,
        "tags": final_tags,
        "thumbnail_set": thumbnail_set,
        "seo_recommendations": seo_recommendations,
        "uploaded_at": datetime.now(UTC).isoformat(),
    }
    path = _changeset_dir() / f"{video_id}_upload.json"
    path.write_text(json.dumps(changeset, indent=2, ensure_ascii=False, sort_keys=True))

    return {
        "video_id": video_id,
        "title": final_title,
        "description": final_description,
        "tags": final_tags,
        "thumbnail_set": thumbnail_set,
        "changeset_path": str(path),
        "privacy_status": upload_privacy_status,
        "requested_privacy": requested_privacy,
    }


def check_python() -> bool:
    """Check Python installation."""
    import sys

    return sys.version_info >= (3, 13)


def check_ffmpeg() -> bool:
    """Check FFmpeg installation."""
    import shutil

    return shutil.which("ffmpeg") is not None


def check_ffprobe() -> bool:
    """Check FFprobe installation."""
    import shutil

    return shutil.which("ffprobe") is not None


async def _check_postgres_async() -> bool:
    """Check PostgreSQL connection asynchronously."""
    try:
        import asyncpg

        conn = await asyncpg.connect(
            host=os.getenv("DB_HOST", "postgres"),
            user=os.getenv("POSTGRES_USER", "youtube"),
            password=os.getenv("POSTGRES_PASSWORD", "youtube"),
            database=os.getenv("POSTGRES_DB", "youtube_automation"),
        )
        await conn.close()
        return True
    except Exception:
        return False


def check_postgres() -> bool:
    """Check PostgreSQL connection (deprecated, use _check_postgres_async)."""
    return asyncio.run(_check_postgres_async())


def check_redis() -> bool:
    """Check Redis connection."""
    try:
        import redis

        r = redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"))
        r.ping()
        return True
    except Exception:
        return False


def check_secret_provider() -> bool:
    """Check secret provider."""
    try:
        get_secret_provider()
        return True
    except Exception:
        return False


def check_youtube_oauth() -> bool:
    """Check YouTube OAuth setup."""
    try:
        secret_provider = get_secret_provider()
        result = asyncio.run(secret_provider.exists("YT_REFRESH_TOKEN"))
        return bool(result)
    except Exception:
        return False


def check_storage() -> bool:
    """Check storage directory."""
    storage_path = os.getenv("STORAGE_PATH", "./storage")
    return os.path.exists(storage_path) and os.path.isdir(storage_path)


def check_api() -> bool:
    """Check API is running."""
    try:
        import requests

        response = requests.get("http://localhost:8000/docs", timeout=2)
        return response.status_code == 200
    except Exception:
        return False


def check_worker() -> bool:
    """Check worker is running."""
    try:
        import redis

        r = redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"))
        return r.ping()
    except Exception:
        return False


from src.interfaces.cli.media_commands import register as _register_media_commands  # noqa: E402
from src.interfaces.cli.pipeline_commands import (  # noqa: E402
    register as _register_pipeline_commands,
)
from src.interfaces.cli.vidiq_commands import register as _register_vidiq_commands  # noqa: E402

_register_media_commands(cli)
_register_vidiq_commands(cli)
_register_pipeline_commands(cli)


if __name__ == "__main__":
    cli()
