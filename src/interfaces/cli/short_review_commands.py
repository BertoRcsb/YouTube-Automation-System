"""Local review preparation and explicit private upload commands."""

from __future__ import annotations

import json
import os
from pathlib import Path

import click

from src.application.services.channel_profile import expected_channel_id
from src.application.services.daily_session_store import DailySessionStore
from src.application.services.daily_shorts_review import (
    confirm_review,
    import_candidate,
    prepare_review,
)


def _store() -> DailySessionStore:
    return DailySessionStore(
        Path(os.getenv("STORAGE_PATH", "storage")).resolve() / "live_sessions",
        expected_channel_id(),
    )


@click.group("short-review")
def short_review() -> None:
    """Review an exact Short version. Approval and private upload are separate."""


@short_review.command("import-review-candidate")
@click.option("--session-id", required=True)
@click.option(
    "--manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True
)
def import_command(session_id: str, manifest: Path) -> None:
    """Import a real edited render into an already registered source session."""
    try:
        row = import_candidate(_store(), session_id, manifest)
        click.echo(json.dumps({"candidate_id": row["candidate_id"], "status": "REVIEW_REQUIRED"}))
    except (ValueError, OSError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc


@short_review.command("prepare-review")
@click.option("--session-id", required=True)
@click.option(
    "--manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True
)
def prepare_command(session_id: str, manifest: Path) -> None:
    """Freeze the exact package and emit a challenge without creating an order."""
    try:
        click.echo(json.dumps(prepare_review(_store(), session_id, manifest), ensure_ascii=False))
    except (ValueError, OSError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc


@short_review.command("confirm-review")
@click.option("--session-id", required=True)
@click.option("--order-id", required=True)
@click.option(
    "--proof", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True
)
def confirm_command(session_id: str, order_id: str, proof: Path) -> None:
    """Register verified external human approval, without uploading."""
    try:
        click.echo(
            json.dumps(
                {
                    "order_id": confirm_review(_store(), session_id, order_id, proof),
                    "status": "AUTHORIZED_PRIVATE_UPLOAD_ONLY",
                }
            )
        )
    except (ValueError, OSError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc


@short_review.command("upload")
@click.option("--session-id", required=True)
@click.option("--order-id", required=True)
def upload_command(session_id: str, order_id: str) -> None:
    """Explicit private upload only; never schedules or makes public."""
    from src.application.services.daily_publication import DailyPublication

    if not order_id.startswith("short-review-"):
        raise click.ClickException("A signed Short review order is required.")
    try:
        click.echo(
            json.dumps(
                DailyPublication(store=_store()).publish_candidate(
                    order_id=order_id, session_id=session_id
                ),
                ensure_ascii=False,
            )
        )
    except (ValueError, OSError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
