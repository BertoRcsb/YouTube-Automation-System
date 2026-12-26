"""Local review and explicit approval commands for a 30-Short release batch."""

from __future__ import annotations

import json

import click

from src.application.services.short_batch import load_and_validate_manifest, write_approval


@click.group(name="shorts-batch")
def short_batch_group() -> None:
    """Validate and approve immutable Short batches; no upload is implicit."""


@short_batch_group.command(name="review")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False))
def review(manifest: str) -> None:
    batch = load_and_validate_manifest(manifest)
    click.echo(
        json.dumps(
            {
                "batch_id": batch.batch_id,
                "status": "READY_FOR_REVIEW",
                "items": len(batch.items),
                "reserves": len(batch.reserves),
                "remote_writes": 0,
                "schedule": [item.publish_at for item in batch.items],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@short_batch_group.command(name="approve")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False))
@click.option("--approved-by", required=True)
def approve(manifest: str, approved_by: str) -> None:
    path = write_approval(manifest, approved_by=approved_by)
    click.echo(json.dumps({"status": "APPROVED", "approval_file": str(path)}, indent=2))


def register(cli: click.Group) -> None:
    cli.add_command(short_batch_group)
