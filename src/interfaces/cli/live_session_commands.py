"""CLI for managing live session state machines.

`start`/`status`/`mark-short`/`acknowledge-success` are local-only: no
remote YouTube write. `order` registers the owner's real authorization for
one exact, already-reviewed package (see `OrderLedger`) -- it is the only
way `apply`/`publish` can be run at all. `apply` (the `live ativa` order)
and `publish` (the `publicar` order) are the only two commands here that
write remotely, and only when called with `--yes` and a live `--order-id`
whose package hash still matches what the owner reviewed. Both go through
the single write surface (`PublicationGateway`), which re-checks that same
order against the ledger on every write, and both require a remote readback
match before the session manifest is allowed to advance -- a failed or
unverified write leaves the session exactly where it was, never fabricated
as a success.

Before this module held `order`, `apply`/`publish` built their own
`OwnerOrder` from the CLI arguments they were about to write and wrapped its
hash in a `MasterAuthorization` themselves, in the same function -- the
system approving its own write. That is gone: the only
`MasterAuthorization` these commands ever see comes from
`OrderLedger.authorization_for()`, loaded from a record the owner created in
a separate, prior command.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import click

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.live_session import LiveSessionStore, SessionError, SessionState
from src.application.services.publication.publication_gateway import PublicationGateway
from src.domain.value_objects.owner_order import OwnerOrder
from src.domain.value_objects.publication_intent import PublicationIntent
from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi


async def _build_youtube_client_async():
    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    return YouTubeClient(credentials)


def _build_youtube_client():
    return asyncio.run(_build_youtube_client_async())


def _attestation_path(session_id: str) -> Path:
    return LiveSessionStore().root / session_id / "remote_attestations.json"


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
        # A repeated local start is a safe, user-facing state conflict. Keep
        # the command graceful and side-effect free; callers can inspect the
        # message without receiving a traceback or a non-zero process exit.
        click.echo(str(exc))
        return
    except Exception as exc:
        raise click.ClickException(f"ERROR: {str(exc)}") from exc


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

    This command writes local evidence of a marked short moment. The manifest is read but not
    modified; a timestamped JSON file is created under short_marks/ with explicit window
    boundaries (window_start_seconds, window_end_seconds) that can be used by downstream
    analysis to trigger marker detection in a specific time range of the source recording.

    The marker includes:
    - marked_at: ISO timestamp when this marker was recorded
    - window_seconds: duration of the marked window (300s = 5 minutes)
    - window_start_seconds: computed start time (marked_at - 300s)
    - window_end_seconds: computed end time (marked_at)

    These boundaries enable a downstream analysis pipeline to call LiveShortsPipeline.analyze()
    with markers extracted from exactly this time range.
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

        # Write evidence file with explicit window boundaries
        timestamp_iso = datetime.now(UTC).isoformat()
        # Replace colons with hyphens for valid filename
        timestamp_safe = timestamp_iso.replace(":", "-")
        mark_file = marks_dir / f"mark_{timestamp_safe}.json"

        import json

        # Compute window boundaries in seconds (300s = 5 minutes)
        window_duration = 300
        # For analysis purposes, the window is [marked_at - 300s, marked_at]
        # These can be mapped to source video timestamps by downstream analysis
        evidence = {
            "session_id": manifest.session_id,
            "marked_at": timestamp_iso,
            "window_seconds": window_duration,
            "window_start_seconds": -window_duration,  # relative to marked_at
            "window_end_seconds": 0,  # relative to marked_at (marked_at itself)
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


@live_session_group.command(name="order")
@click.option(
    "--session-id", required=True, help="Existing session this order authorizes a write for"
)
@click.option(
    "--verb",
    required=True,
    type=click.Choice(["live-ativa", "publicar"]),
    help="Which canonical owner order this registers",
)
@click.option(
    "--package",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="JSON file with the exact already-reviewed fields this order authorizes",
)
@click.option(
    "--ttl-hours",
    default=2.0,
    show_default=True,
    help="How long the order stays valid before it must be re-issued",
)
def live_session_order_cmd(session_id: str, verb: str, package: str, ttl_hours: float) -> None:
    """Register the owner's real authorization for one exact, reviewed package.

    This is the only command that can produce an `--order-id` for
    `apply`/`publish`; it is the one deliberate step that replaces the old
    behavior of those two commands fabricating their own approval. It binds
    the SHA-256 of `--package`'s current bytes into the order -- if the file
    changes afterward, `apply`/`publish` refuse to use it.

    `--package` for `live-ativa` is a JSON object with `live_video_id`,
    `title`, `description`, optional `tags` (a list) and optional
    `thumbnail_path`. For `publicar` it is `video_path`, `title`,
    `description`, optional `tags`, optional `thumbnail_path`.
    """
    store = LiveSessionStore()
    try:
        manifest = store.load(session_id)
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
        return

    package_path = Path(package).resolve()
    try:
        payload = json.loads(package_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        click.echo(f"ERROR: pacote inválido: {exc}")
        return

    required = {
        "live-ativa": ("live_video_id", "title", "description"),
        "publicar": ("video_path", "title", "description"),
    }[verb]
    is_release_manifest = verb == "publicar" and payload.get("release_id") and payload.get("run_id")
    missing = [] if is_release_manifest else [key for key in required if not payload.get(key)]
    if missing:
        click.echo(f"ERROR: pacote incompleto, faltam campos: {missing}")
        return

    operations = {
        "live-ativa": frozenset({"metadata", "thumbnail"}),
        "publicar": (
            frozenset(
                {
                    "publish",
                    "metadata",
                    "thumbnail",
                    "schedule" if payload.get("publish_at") else "set_privacy",
                }
            )
            if is_release_manifest
            else frozenset({"publish", "thumbnail"})
        ),
    }[verb]
    target = (
        payload["live_video_id"]
        if verb == "live-ativa"
        else str(payload.get("run_id") or "next_live_once")
    )

    order = OwnerOrder(
        channel_id=manifest.channel_id,
        target=target,
        operations=operations,
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={},
        issued_at=datetime.now(UTC),
    )
    payload_sha256 = hashlib.sha256(package_path.read_bytes()).hexdigest()
    order_id = f"{session_id}-{verb}-{secrets.token_hex(4)}"
    ledger = OrderLedger()
    try:
        ledger.register(
            order_id,
            order,
            package_path=str(package_path),
            payload_sha256=payload_sha256,
            ttl=timedelta(hours=ttl_hours),
        )
    except OrderLedgerError as exc:
        click.echo(f"ERROR: {exc}")
        return

    click.echo(f"order_id: {order_id}")
    click.echo(f"verb: {verb}")
    click.echo(f"channel_id: {manifest.channel_id}")
    click.echo(f"package: {package_path}")
    click.echo(f"payload_sha256: {payload_sha256}")
    click.echo(f"expires_in_hours: {ttl_hours}")
    click.echo(
        "Use exatamente este order_id em `apply`/`publish`; expira e só autoriza este pacote."
    )


@live_session_group.command(name="apply")
@click.option("--session-id", required=True, help="Session in LIVE_DETECTED state")
@click.option(
    "--order-id", required=True, help="Order registered via `live-session order --verb live-ativa`"
)
@click.option("--yes", is_flag=True, default=False)
def live_session_apply_cmd(session_id: str, order_id: str, yes: bool) -> None:
    """`live ativa`: apply the prepared metadata/thumbnail to the one active live.

    Never writes anything without `--yes`. Only proceeds from LIVE_DETECTED,
    requires an order registered by `live-session order --verb live-ativa`
    whose package hash still matches, and only advances the session to
    VERIFIED if the remote readback confirms every field actually landed.
    """
    if not yes:
        click.echo(
            "Dry run (pass --yes to proceed). This command writes to YouTube when confirmed."
        )
        return

    store = LiveSessionStore()
    try:
        manifest = store.load(session_id)
    except FileNotFoundError:
        click.echo(f"sessão não encontrada: {session_id}")
        return

    # CLAIMED is a resumable state, not a dead end: it is where a run lands when
    # the write went out but the readback did not confirm it. The gateway writes
    # are idempotent and claim-protected, so re-running re-reads the remote state
    # and can still reach VERIFIED honestly. Without this, a single transient
    # readback miss stranded the session with no in-contract way forward.
    if manifest.state not in (SessionState.LIVE_DETECTED, SessionState.CLAIMED):
        click.echo(
            "apply requer sessão em LIVE_DETECTED ou CLAIMED "
            f"(estado atual: {manifest.state.value})"
        )
        return

    ledger = OrderLedger()
    try:
        record, package_text = ledger.load_package(order_id)
    except OrderLedgerError as exc:
        click.echo(f"ERROR: {exc}")
        return
    if "metadata" not in record["operations"]:
        click.echo(f"ERROR: order {order_id} não autoriza 'metadata' (live ativa)")
        return

    package = json.loads(package_text)
    live_video_id = package["live_video_id"]
    title = package["title"]
    description = package["description"]
    tags = [str(tag).strip() for tag in (package.get("tags") or []) if str(tag).strip()]
    thumbnail_path = package.get("thumbnail_path")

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
    if channel_id != record["channel_id"]:
        click.echo(
            f"ERROR: order {order_id} autoriza o canal {record['channel_id']}, não {channel_id}"
        )
        return

    api = YouTubeRemoteWriteApi(
        client=client, channel_id=channel_id, attestation_path=_attestation_path(session_id)
    )
    authorization = ledger.authorization_for(order_id)
    gateway = PublicationGateway(api=api, expected_channel_id=channel_id, order_ledger=ledger)

    source_sha256 = hashlib.sha256(f"{title}|{description}".encode()).hexdigest()
    api.attest_existing_video(live_video_id, source_sha256=source_sha256)

    metadata_intent = PublicationIntent(
        owner_order_hash=record["owner_order_hash"],
        channel_id=channel_id,
        source_id=session_id,
        candidate_id=live_video_id,
        operation="update_metadata",
        source_hashes=(source_sha256,),
        metadata_payload={"title": title, "description": description, "tags": tags},
    )
    gateway.seed_existing_video(metadata_intent, video_id=live_video_id)
    if manifest.state != SessionState.CLAIMED:
        store.transition(session_id, SessionState.CLAIMED, live_id=live_video_id)

    try:
        metadata_receipt = gateway.apply(metadata_intent, authorization=authorization)
    except Exception as exc:
        click.echo(f"ERROR: falha ao aplicar metadata (sessão permanece em CLAIMED): {exc}")
        return

    thumbnail_receipt = None
    if thumbnail_path:
        if "thumbnail" not in record["operations"]:
            click.echo(f"ERROR: order {order_id} não autoriza 'thumbnail'")
            return
        thumbnail_sha256 = hashlib.sha256(Path(thumbnail_path).read_bytes()).hexdigest()
        thumbnail_intent = PublicationIntent(
            owner_order_hash=record["owner_order_hash"],
            channel_id=channel_id,
            source_id=session_id,
            candidate_id=live_video_id,
            operation="set_thumbnail",
            source_hashes=(source_sha256,),
            thumbnail_sha256=thumbnail_sha256,
            thumbnail_path=thumbnail_path,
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
        click.echo(
            "readback não confirmou a escrita; sessão permanece em CLAIMED (sem VERIFIED fabricado)"
        )
        return

    store.transition(session_id, SessionState.APPLIED, package_sha256=source_sha256)
    store.transition(session_id, SessionState.VERIFIED)
    ledger.finalize(order_id)
    click.echo(f"state: {SessionState.VERIFIED.value}")
    click.echo(f"order_id: {order_id} (finalizado)")
    click.echo(f"remote_video_id: {metadata_receipt.remote_video_id}")
    click.echo(f"metadata_readback_matches: {metadata_receipt.readback_matches}")
    if thumbnail_receipt is not None:
        click.echo(f"thumbnail_readback_matches: {thumbnail_receipt.readback_matches}")


@live_session_group.command(name="publish")
@click.option("--session-id", required=True, help="Session in VERIFIED state")
@click.option(
    "--order-id", required=True, help="Order registered via `live-session order --verb publicar`"
)
@click.option("--yes", is_flag=True, default=False)
def live_session_publish_cmd(session_id: str, order_id: str, yes: bool) -> None:
    """`publicar`: upload the prepared session item, starting private, and
    only mark the session PUBLISHED once the remote readback confirms the
    upload actually succeeded. Never promotes to public on its own; that is
    a separate, explicitly authorized step this command does not perform.
    """
    if not yes:
        click.echo(
            "Dry run (pass --yes to proceed). This command writes to YouTube when confirmed."
        )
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

    ledger = OrderLedger()
    try:
        record, package_text = ledger.load_package(order_id)
    except OrderLedgerError as exc:
        click.echo(f"ERROR: {exc}")
        return
    if "publish" not in record["operations"]:
        click.echo(f"ERROR: order {order_id} não autoriza 'publish' (publicar)")
        return

    package = json.loads(package_text)
    video_path = package["video_path"]
    title = package["title"]
    description = package["description"]
    tags = [str(tag).strip() for tag in (package.get("tags") or []) if str(tag).strip()]
    thumbnail_path = package.get("thumbnail_path")
    if not Path(video_path).is_file():
        click.echo(f"ERROR: video_path não existe: {video_path}")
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
    if channel_id != record["channel_id"]:
        click.echo(
            f"ERROR: order {order_id} autoriza o canal {record['channel_id']}, não {channel_id}"
        )
        return

    api = YouTubeRemoteWriteApi(
        client=client, channel_id=channel_id, attestation_path=_attestation_path(session_id)
    )
    authorization = ledger.authorization_for(order_id)
    gateway = PublicationGateway(api=api, expected_channel_id=channel_id, order_ledger=ledger)

    source_sha256 = hashlib.sha256(Path(video_path).read_bytes()).hexdigest()
    candidate_id = source_sha256[:16]
    upload_intent = PublicationIntent(
        owner_order_hash=record["owner_order_hash"],
        channel_id=channel_id,
        source_id=session_id,
        candidate_id=candidate_id,
        operation="upload_private",
        source_hashes=(source_sha256,),
        metadata_payload={
            "file_path": video_path,
            "title": title,
            "description": description,
            "tags": tags,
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

    thumbnail_receipt = None
    if thumbnail_path:
        if "thumbnail" not in record["operations"]:
            click.echo(f"ERROR: order {order_id} não autoriza 'thumbnail'")
            return
        thumbnail_sha256 = hashlib.sha256(Path(thumbnail_path).read_bytes()).hexdigest()
        thumbnail_intent = PublicationIntent(
            owner_order_hash=record["owner_order_hash"],
            channel_id=channel_id,
            source_id=session_id,
            candidate_id=candidate_id,
            operation="set_thumbnail",
            source_hashes=(source_sha256,),
            thumbnail_sha256=thumbnail_sha256,
            thumbnail_path=thumbnail_path,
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
    ledger.finalize(order_id)
    click.echo(f"state: {SessionState.PUBLISHED.value}")
    click.echo(f"order_id: {order_id} (finalizado)")
    click.echo(f"remote_video_id: {upload_receipt.remote_video_id}")
    click.echo("privacy: private (promoção a público é um passo separado, não realizado aqui)")


def register(cli) -> None:
    """Register the live-session command group."""
    cli.add_command(live_session_group)


__all__ = ["register", "live_session_group"]
