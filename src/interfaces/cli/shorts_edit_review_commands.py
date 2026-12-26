"""Spec 030: read-only explicit-ID Shorts editing readiness."""

import asyncio
import json
from datetime import datetime

import click

from src.application.services.learning.shorts_edit_review import (
    ANALYTICS_TZ,
    inspect_ids,
    validate_ids,
)


@click.command("shorts-edit-review")
@click.argument("video_ids", nargs=-1, required=True)
def shorts_edit_review(video_ids: tuple[str, ...]) -> None:
    """Diagnóstico somente leitura, para 1 a 12 IDs de Shorts próprios."""

    try:
        ids = validate_ids(list(video_ids))
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None

    async def run() -> dict:
        from src.application.services.channel_profile import expected_channel_id
        from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
        from src.interfaces.cli.live_commands import _build_youtube_client_async

        channel_id = expected_channel_id()
        youtube = await _build_youtube_client_async()
        analytics = YouTubeAnalyticsClient(youtube.credentials)
        return await inspect_ids(
            youtube,
            analytics,
            channel_id=channel_id,
            video_ids=ids,
            today=datetime.now(ANALYTICS_TZ).date(),
        )

    try:
        result = asyncio.run(run())
    except Exception:
        raise click.ClickException(
            "Não foi possível verificar os IDs ou acessar o canal/Analytics."
        ) from None
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


def register(cli):
    cli.add_command(shorts_edit_review)
