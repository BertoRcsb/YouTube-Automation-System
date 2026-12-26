"""CLI for local/PS5 ingestion and local Shorts rendering."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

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
@click.option(
    "--layout-mode", type=click.Choice(["honest_graphic", "center_crop"]), default="honest_graphic"
)
@click.option("--subtitles", "subtitles_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--hook", "hook_text", default=None)
@click.option("--cta", "cta_text", default=None)
def render_short_command(
    source: str,
    output: str,
    start_seconds: float,
    end_seconds: float,
    execute: bool,
    layout_mode: str,
    subtitles_path: str | None,
    hook_text: str | None,
    cta_text: str | None,
) -> None:
    """Create a 9:16 render manifest, optionally executing FFmpeg locally."""
    result = ShortsRenderer().render(
        source,
        output,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        dry_run=not execute,
        layout_mode=layout_mode,
        subtitles_path=subtitles_path,
        hook_text=hook_text,
        cta_text=cta_text,
    )
    click.echo(json.dumps(asdict(result), indent=2, default=str))


@media_group.command(name="render-plan")
@click.argument("job", type=click.Path(exists=True, dir_okay=False))
@click.option("--background", is_flag=True)
def render_plan_command(job: str, background: bool) -> None:
    """Render an ordered local edit plan from a JSON file."""
    # Fail synchronously before a native Windows background launch can
    # return success while its unsupported worker fails asynchronously.
    if os.name == "nt":
        raise click.ClickException(
            "resumable rendering requires Linux/WSL; native Windows is unsupported"
        )
    from src.infrastructure.video.render import RenderOptions, render_edit_plan

    job_path = Path(job).resolve()
    try:
        data = json.loads(job_path.read_text())
        options = RenderOptions(**data.get("options", {}))
        work = Path(data["work_dir"]).resolve()
        if background:
            work.mkdir(parents=True, exist_ok=True)
            with (work / "background.log").open("ab") as log:
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "src.interfaces.cli.media_commands",
                        "render-plan",
                        str(job_path),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
            click.echo(str(work))
        else:
            click.echo(
                render_edit_plan(
                    data["source"],
                    data["output"],
                    data["segments"],
                    data["work_dir"],
                    options=options,
                )
            )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@media_group.command(name="render-status")
@click.argument("work_dir", type=click.Path(file_okay=False))
def render_status_command(work_dir: str) -> None:
    """Inspect the durable local render state."""
    from src.infrastructure.video.render import render_status

    click.echo(json.dumps(render_status(work_dir), indent=2))


def register(cli: click.Group) -> None:
    cli.add_command(media_group)


if __name__ == "__main__":
    media_group()
