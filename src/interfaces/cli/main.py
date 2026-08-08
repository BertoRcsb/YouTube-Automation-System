import asyncio
import os
import sys

import click
import structlog

from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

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

    client_secrets_path = click.prompt(
        "Path to client_secret.json",
        type=click.Path(exists=True),
        default="client_secret.json",
    )

    if not os.path.exists(client_secrets_path):
        click.echo(f"✗ File not found: {client_secrets_path}", err=True)
        sys.exit(1)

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
        "PostgreSQL": check_postgres(),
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
    click.echo("Syncing YouTube Channel")
    click.echo("=" * 50)
    click.echo("This command will be implemented in Phase 7")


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
def approve(video_id):
    """Approve video for publication."""
    click.echo(f"Approving video: {video_id}")
    click.echo("This command will be implemented in Phase 13")


@cli.command()
@click.argument("video_id")
def publish(video_id):
    """Publish video to YouTube."""
    click.echo(f"Publishing video: {video_id}")
    click.echo("This command will be implemented in Phase 14")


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


def check_postgres() -> bool:
    """Check PostgreSQL connection."""
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", "postgres"),
            user=os.getenv("POSTGRES_USER", "youtube"),
            password=os.getenv("POSTGRES_PASSWORD", "youtube"),
            database=os.getenv("POSTGRES_DB", "youtube_automation"),
        )
        conn.close()
        return True
    except Exception:
        return False


def check_redis() -> bool:
    """Check Redis connection."""
    try:
        import redis
        r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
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
        r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
        return r.ping()
    except Exception:
        return False


if __name__ == "__main__":
    cli()
