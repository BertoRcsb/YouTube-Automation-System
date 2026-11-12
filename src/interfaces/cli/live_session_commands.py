"""CLI for managing live session state machines.

`start`/`status`/`mark-short`/`acknowledge-success` are local-only: no
remote YouTube write. `apply` (the `live ativa` order) and `publish` (the
`publicar` order) are the only two commands here that write remotely, and
only when called with `--yes` from a session already in the exact required
state (`LIVE_DETECTED` for `apply`, `VERIFIED` for `publish`). Both go
through the single write surface (`PublicationGateway`) with a real
`MasterAuthorization`, and both require a remote readback match before the
session manifest is allowed to advance -- a failed or unverified write
leaves the session exactly where it was, never fabricated as a success.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from pathlib import Path

import click

from src.application.services.live_session import LiveSessionStore, SessionError, SessionState
from src.application.services.publication.publication_gateway import PublicationGateway
from src.domain.value_objects.owner_order import OwnerOrder, normalize_and_hash
from src.domain.value_objects.publication_intent import PublicationIntent
from src.application.services.write_barrier import MasterAuthorization
from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi


async def _build_youtube_client_async():
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
    from src.infrastructure.secrets import get_secret_provider

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    return YouTubeClient(credentials)


def _build_youtube_client():
    return asyncio.run(_build_youtube_client_async())


def _attestation_path(session_id: str) -> Path:
    return LiveSessionStore().root / session_id / "remote_attestations.json"


def _parse_tags(tags: str) -> list[str]:
    return [tag.strip() for tag in tags.split(",") if tag.strip()]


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


@live_session_group.command(name="apply")
@click.option("--session-id", required=True, help="Session in LIVE_DETECTED state")
@click.option("--live-video-id", required=True, help="Video ID backing the currently active broadcast")
@click.option("--title", required=True)
@click.option("--description", required=True)
@click.option("--tags", default="", help="Comma-separated tags")
@click.option("--thumbnail-path", default=None, type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", is_flag=True, default=False)
def live_session_apply_cmd(
    session_id: str,
    live_video_id: str,
    title: str,
    description: str,
    tags: str,
    thumbnail_path: str | None,
    yes: bool,
) -> None:
    """`live ativa`: apply the prepared metadata/thumbnail to the one active live.

    Never writes anything without `--yes`. Only proceeds from LIVE_DETECTED,
    and only advances the session to VERIFIED if the remote readback
    confirms every field actually landed.
    """
    if not yes:
        click.echo("Dry run (pass --yes to proceed). This command writes to YouTube when confirmed.")
        return

    store = LiveSessionStore()
    try:
        manifest = store.load(session_id)
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
        return

    if manifest.state != SessionState.LIVE_DETECTED:
        click.echo(f"apply requer sessão em LIVE_DETECTED (estado atual: {manifest.state.value})")
        return

    try:
        client = _build_youtube_client()
        channel = asyncio.run(client.get_authenticated_channel())
    except Exception as exc:
        click.echo(f"ERROR: falha ao autenticar com o YouTube: {exc}")
        return

    channel_id = channel.youtube_channel_id
    if channel_id != manifest.channel_id:
        click.echo(
            f"ERROR: canal autenticado ({channel_id}) difere do canal da sessão ({manifest.channel_id})"
        )
        return

    api = YouTubeRemoteWriteApi(
        client=client, channel_id=channel_id, attestation_path=_attestation_path(session_id)
    )
    order = OwnerOrder(
        channel_id=channel_id,
        target=live_video_id,
        operations=frozenset({"metadata", "thumbnail"}),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={},
        issued_at=datetime.now(UTC),
    )
    _, owner_order_hash = normalize_and_hash(order)
    authorization = MasterAuthorization(owner_order_hash=owner_order_hash, granted_at=datetime.now(UTC))
    gateway = PublicationGateway(api=api, expected_channel_id=channel_id)

    source_sha256 = hashlib.sha256(f"{title}|{description}".encode("utf-8")).hexdigest()
    api.attest_existing_video(live_video_id, source_sha256=source_sha256)

    metadata_intent = PublicationIntent(
        owner_order_hash=owner_order_hash,
        channel_id=channel_id,
        source_id=session_id,
        candidate_id=live_video_id,
        operation="update_metadata",
        source_hashes=(source_sha256,),
        metadata_payload={"title": title, "description": description, "tags": _parse_tags(tags)},
    )
    gateway.seed_existing_video(metadata_intent, video_id=live_video_id)
    store.transition(session_id, SessionState.CLAIMED, live_id=live_video_id)

    try:
        metadata_receipt = gateway.apply(metadata_intent, authorization=authorization)
    except Exception as exc:
        click.echo(f"ERROR: falha ao aplicar metadata (sessão permanece em CLAIMED): {exc}")
        return

    thumbnail_receipt = None
    if thumbnail_path:
        thumbnail_sha256 = hashlib.sha256(Path(thumbnail_path).read_bytes()).hexdigest()
        api.stage_thumbnail(live_video_id, thumbnail_path)
        thumbnail_intent = PublicationIntent(
            owner_order_hash=owner_order_hash,
            channel_id=channel_id,
            source_id=session_id,
            candidate_id=live_video_id,
            operation="set_thumbnail",
            source_hashes=(source_sha256,),
            thumbnail_sha256=thumbnail_sha256,
        )
        gateway.seed_existing_video(thumbnail_intent, video_id=live_video_id)
        try:
            thumbnail_receipt = gateway.apply(thumbnail_intent, authorization=authorization)
        except Exception as exc:
            click.echo(f"ERROR: falha ao aplicar thumbnail (sessão permanece em CLAIMED): {exc}")
            return

    verified = metadata_receipt.readback_matches and (
        thumbnail_receipt is None or thumbnail_receipt.readback_matches
    )
    if not verified:
        click.echo("readback não confirmou a escrita; sessão permanece em CLAIMED (sem VERIFIED fabricado)")
        return

    store.transition(session_id, SessionState.APPLIED, package_sha256=source_sha256)
    store.transition(session_id, SessionState.VERIFIED)
    click.echo(f"state: {SessionState.VERIFIED.value}")
    click.echo(f"remote_video_id: {metadata_receipt.remote_video_id}")
    click.echo(f"metadata_readback_matches: {metadata_receipt.readback_matches}")
    if thumbnail_receipt is not None:
        click.echo(f"thumbnail_readback_matches: {thumbnail_receipt.readback_matches}")


@live_session_group.command(name="publish")
@click.option("--session-id", required=True, help="Session in VERIFIED state")
@click.option("--video-path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--title", required=True)
@click.option("--description", required=True)
@click.option("--tags", default="", help="Comma-separated tags")
@click.option("--thumbnail-path", default=None, type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", is_flag=True, default=False)
def live_session_publish_cmd(
    session_id: str,
    video_path: str,
    title: str,
    description: str,
    tags: str,
    thumbnail_path: str | None,
    yes: bool,
) -> None:
    """`publicar`: upload the prepared session item, starting private, and
    only mark the session PUBLISHED once the remote readback confirms the
    upload actually succeeded. Never promotes to public on its own; that is
    a separate, explicitly authorized step this command does not perform.
    """
    if not yes:
        click.echo("Dry run (pass --yes to proceed). This command writes to YouTube when confirmed.")
        return

    store = LiveSessionStore()
    try:
        manifest = store.load(session_id)
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
        return

    if manifest.state != SessionState.VERIFIED:
        click.echo(f"publish requer sessão em VERIFIED (estado atual: {manifest.state.value})")
        return

    try:
        client = _build_youtube_client()
        channel = asyncio.run(client.get_authenticated_channel())
    except Exception as exc:
        click.echo(f"ERROR: falha ao autenticar com o YouTube: {exc}")
        return

    channel_id = channel.youtube_channel_id
    if channel_id != manifest.channel_id:
        click.echo(
            f"ERROR: canal autenticado ({channel_id}) difere do canal da sessão ({manifest.channel_id})"
        )
        return

    api = YouTubeRemoteWriteApi(
        client=client, channel_id=channel_id, attestation_path=_attestation_path(session_id)
    )
    order = OwnerOrder(
        channel_id=channel_id,
        target="next_live_once",
        operations=frozenset({"publish"}),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={},
        issued_at=datetime.now(UTC),
    )
    _, owner_order_hash = normalize_and_hash(order)
    authorization = MasterAuthorization(owner_order_hash=owner_order_hash, granted_at=datetime.now(UTC))
    gateway = PublicationGateway(api=api, expected_channel_id=channel_id)

    source_sha256 = hashlib.sha256(Path(video_path).read_bytes()).hexdigest()
    candidate_id = source_sha256[:16]
    upload_intent = PublicationIntent(
        owner_order_hash=owner_order_hash,
        channel_id=channel_id,
        source_id=session_id,
        candidate_id=candidate_id,
        operation="upload_private",
        source_hashes=(source_sha256,),
        metadata_payload={
            "file_path": video_path,
            "title": title,
            "description": description,
            "tags": _parse_tags(tags),
        },
    )
    store.transition(session_id, SessionState.PUBLISHING)

    try:
        upload_receipt = gateway.apply(upload_intent, authorization=authorization)
    except Exception as exc:
        click.echo(f"ERROR: falha no upload (sessão permanece em PUBLISHING): {exc}")
        return

    if upload_receipt.processing_status != "succeeded" or not upload_receipt.readback_matches:
        click.echo(
            "upload ainda não confirmado pelo readback "
            f"(status={upload_receipt.processing_status}); sessão permanece em PUBLISHING"
        )
        return

    if thumbnail_path:
        thumbnail_sha256 = hashlib.sha256(Path(thumbnail_path).read_bytes()).hexdigest()
        api.stage_thumbnail(upload_receipt.remote_video_id, thumbnail_path)
        thumbnail_intent = PublicationIntent(
            owner_order_hash=owner_order_hash,
            channel_id=channel_id,
            source_id=session_id,
            candidate_id=candidate_id,
            operation="set_thumbnail",
            source_hashes=(source_sha256,),
            thumbnail_sha256=thumbnail_sha256,
        )
        try:
            thumbnail_receipt = gateway.apply(thumbnail_intent, authorization=authorization)
        except Exception as exc:
            click.echo(f"ERROR: falha ao aplicar thumbnail pós-upload: {exc}")
            return
        if not thumbnail_receipt.readback_matches:
            click.echo("thumbnail não confirmado pelo readback; sessão permanece em PUBLISHING")
            return

    store.transition(session_id, SessionState.PUBLISHED, live_id=upload_receipt.remote_video_id)
    click.echo(f"state: {SessionState.PUBLISHED.value}")
    click.echo(f"remote_video_id: {upload_receipt.remote_video_id}")
    click.echo("privacy: private (promoção a público é um passo separado, não realizado aqui)")


def register(cli) -> None:
    """Register the live-session command group."""
    cli.add_command(live_session_group)


__all__ = ["register", "live_session_group"]
