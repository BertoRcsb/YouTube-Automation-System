"""CLI for managing live session state machines.

No command in this file performs a remote YouTube write. All operations
are local state transitions stored in the session manifest, supporting
the natural-language workflow where humans authorize and verify each step
before the publishing services consume the manifest.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import click

from src.application.services.live_session import LiveSessionStore, SessionError


@click.group(name="live-session")
def live_session_group() -> None:
    """Manage live session state and capture windows."""


@live_session_group.command(name="start")
@click.option("--session-id", required=True, help="Unique session identifier")
@click.option("--channel-id", required=True, help="YouTube channel ID")
@click.option("--game", required=True, help="Game title for this session")
def live_session_start_cmd(session_id: str, channel_id: str, game: str) -> None:
    """Create a new live session manifest."""
    try:
        store = LiveSessionStore()
        manifest = store.create(session_id=session_id, channel_id=channel_id, game=game)
        click.echo(f"session_id: {manifest.session_id}")
        click.echo(f"channel_id: {manifest.channel_id}")
        click.echo(f"game: {manifest.game}")
        click.echo(f"state: {manifest.state.value}")
        click.echo(f"created_at: {manifest.created_at}")
    except SessionError as exc:
        click.echo(str(exc))
    except Exception as exc:
        click.echo(f"ERROR: {str(exc)}")


@live_session_group.command(name="status")
@click.option("--session-id", required=True, help="Session identifier to inspect")
def live_session_status_cmd(session_id: str) -> None:
    """Show current session state and recent events."""
    try:
        store = LiveSessionStore()
        manifest = store.load(session_id)
        click.echo(f"session_id: {manifest.session_id}")
        click.echo(f"state: {manifest.state.value}")
        click.echo(f"created_at: {manifest.created_at}")
        click.echo(f"live_id: {manifest.live_id}")
        click.echo(f"event_count: {len(manifest.events)}")
        if manifest.events:
            click.echo("recent_events:")
            for event in manifest.events[-3:]:
                click.echo(f"  - at: {event.get('at')}")
                click.echo(f"    from: {event.get('from')}")
                click.echo(f"    to: {event.get('to')}")
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
    except Exception as exc:
        click.echo(f"ERROR: {str(exc)}")


@live_session_group.command(name="mark-short")
@click.option("--session-id", required=True, help="Session to mark capture window for")
def live_session_mark_short_cmd(session_id: str) -> None:
    """Record a capture window marker for the last 300 seconds.

    This command writes local evidence of a marked short moment without
    performing analysis or state transitions. The manifest is read but not
    modified; only a timestamped JSON file is created under short_marks/.
    """
    try:
        store = LiveSessionStore()
        manifest = store.load(session_id)

        # Check that session is in a capturing state
        if manifest.state.value not in ("CAPTURING", "LIVE_DETECTED"):
            click.echo(
                f"mark-short requer sessão em captura (estado atual: {manifest.state.value})"
            )
            return

        # Create short_marks directory
        marks_dir = store.root / session_id / "short_marks"
        marks_dir.mkdir(parents=True, exist_ok=True)

        # Write evidence file
        timestamp_iso = datetime.now(UTC).isoformat()
        # Replace colons with hyphens for valid filename
        timestamp_safe = timestamp_iso.replace(":", "-")
        mark_file = marks_dir / f"mark_{timestamp_safe}.json"

        import json

        evidence = {
            "session_id": manifest.session_id,
            "marked_at": timestamp_iso,
            "window_seconds": 300,
        }
        mark_file.write_text(json.dumps(evidence, indent=2, ensure_ascii=False))
        click.echo(f"marked: {str(mark_file)}")

    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
    except Exception as exc:
        click.echo(f"ERROR: {str(exc)}")


@live_session_group.command(name="acknowledge-success")
@click.option("--session-id", required=True, help="Session to acknowledge")
@click.option("--message", required=True, help="Success acknowledgement message")
def live_session_acknowledge_success_cmd(session_id: str, message: str) -> None:
    """Acknowledge successful publishing and transition to OWNER_CONFIRMED.

    Requires the session to already be in PUBLISHED state.
    """
    try:
        store = LiveSessionStore()
        manifest = store.acknowledge_success(session_id, message)
        click.echo(f"state: {manifest.state.value}")
        click.echo(f"owner_success_ack: {manifest.owner_success_ack}")
    except SessionError as exc:
        click.echo(str(exc))
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
    except Exception as exc:
        click.echo(f"ERROR: {str(exc)}")


def register(cli) -> None:
    """Register the live-session command group."""
    cli.add_command(live_session_group)


__all__ = ["register", "live_session_group"]
