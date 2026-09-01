"""CLI for local/PS5 ingestion and local Shorts rendering."""

from __future__ import annotations

import json
import os
from dataclasses import asdict

import click

from src.application.services.media_ingestion import MediaIngestionService
from src.application.services.shorts_renderer import ShortsRenderer


@click.group(name="media")
def media_group() -> None:
    """Prepare local media; never writes to YouTube."""


@media_group.command(name="ingest")
@click.argument("source", type=click.Path(exists=True, dir_okay=False))
@click.option("--source-kind", type=click.Choice(["local", "ps5_export"]), default="local")
@click.option("--settle-seconds", type=click.FloatRange(min=0), default=2.0)
def ingest_command(source: str, source_kind: str, settle_seconds: float) -> None:
    """Copy a stable recording into checksum-addressed local storage."""
    service = MediaIngestionService(os.getenv("STORAGE_PATH", "./storage"))
    result = service.ingest(source, source_kind=source_kind, settle_seconds=settle_seconds)
    click.echo(json.dumps(asdict(result), indent=2, default=str))


@media_group.command(name="render-short")
@click.argument("source", type=click.Path(exists=True, dir_okay=False))
@click.argument("output", type=click.Path(dir_okay=False))
@click.option("--start", "start_seconds", type=click.FloatRange(min=0), required=True)
@click.option("--end", "end_seconds", type=click.FloatRange(min=0), required=True)
@click.option("--execute", is_flag=True, help="Run FFmpeg locally. Default is dry-run.")
def render_short_command(
    source: str, output: str, start_seconds: float, end_seconds: float, execute: bool
) -> None:
    """Create a 9:16 render manifest, optionally executing FFmpeg locally."""
    result = ShortsRenderer().render(
        source, output, start_seconds=start_seconds, end_seconds=end_seconds, dry_run=not execute
    )
    click.echo(json.dumps(asdict(result), indent=2, default=str))


def register(cli: click.Group) -> None:
    cli.add_command(media_group)
