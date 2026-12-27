"""Owner-approved recovery of an interrupted live into a separate session."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import click

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.channel_profile import expected_channel_id
from src.application.services.daily_session_store import DailySessionStore
from src.application.services.live_recovery import (
    RecoveryPendingError,
    child_id,
    create_recovery_child,
    load_recovery_child,
    recovery_metadata,
    verified_source,
    verify_remote_recovery,
)


def _composition() -> tuple[DailySessionStore, OrderLedger]:
    storage = Path(os.getenv("STORAGE_PATH", "storage")).resolve()
    return DailySessionStore(storage / "live_sessions", expected_channel_id()), OrderLedger(
        storage / "authority" / "orders"
    )


def _emit(payload: dict) -> None:
    click.echo(json.dumps(payload, ensure_ascii=False))


@click.group("recover-live")
def recover_live() -> None:
    """Reuse a verified prior live package; no rebinding or publishing."""


@recover_live.command("prepare")
@click.option("--source-session", required=True)
@click.option("--target-live", required=True)
@click.option(
    "--finalizando", is_flag=True, help="Autoriza somente o sufixo FINALIZANDO no título."
)
@click.option(
    "--local-only",
    is_flag=True,
    help="Verifica a origem local e mostra prévia; não acessa rede nem cria sessão.",
)
def prepare(source_session: str, target_live: str, finalizando: bool, local_only: bool) -> None:
    """Get a local package after a read-only exact-channel preflight."""
    try:
        store, ledger = _composition()
        _, source, provenance = verified_source(store, ledger, source_session, target_live)
        metadata = recovery_metadata(source, finalizando=finalizando)
        session_id = child_id(store.channel_id, source_session, target_live)
        if local_only:
            _emit(
                {
                    "status": "PENDING_REMOTE_PREFLIGHT",
                    "session_id": session_id,
                    "provenance": provenance,
                    "preview": metadata,
                    "remote_write_performed": False,
                    "local_session_created": False,
                }
            )
            return
        from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi
        from src.interfaces.cli.live_session_commands import _build_youtube_client

        client = _build_youtube_client()
        api = YouTubeRemoteWriteApi(
            client, store.channel_id, store.directory(source_session) / "remote_attestations.json"
        )
        preflight = verify_remote_recovery(client, api, store.channel_id, source, provenance)
        state = create_recovery_child(
            store, ledger, source_session, target_live, finalizando=finalizando, preflight=preflight
        )
        path = Path(state["live_package"])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        _emit(
            {
                "status": "RECOVERY_READY_FOR_REVIEW",
                "session_id": state["session_id"],
                "target_live": target_live,
                "package_sha256": digest,
                "package": str(path),
                "preview": metadata,
                "remote_write_performed": False,
                "studio_status": "STUDIO_ASSISTED_PENDING",
                "next_command": f"recover-live apply --source-session {source_session} --target-live {target_live} --package-sha256 {digest}",
            }
        )
    except RecoveryPendingError as exc:
        _emit({"status": "PENDING", "reason": str(exc), "remote_write_performed": False})
        raise click.exceptions.Exit(2) from None
    except Exception as exc:
        _emit({"status": "PENDING", "reason": type(exc).__name__, "remote_write_performed": False})
        raise click.exceptions.Exit(2) from None


@recover_live.command("apply")
@click.option("--source-session", required=True)
@click.option("--target-live", required=True)
@click.option("--package-sha256", required=True)
def apply(source_session: str, target_live: str, package_sha256: str) -> None:
    """Apply the exact reviewed recovery package to that existing live only."""
    try:
        store, ledger = _composition()
        state, _ = load_recovery_child(
            store, ledger, source_session, target_live, expected_sha=package_sha256
        )
    except RecoveryPendingError as exc:
        _emit({"status": "PENDING", "reason": str(exc), "remote_write_performed": False})
        raise click.exceptions.Exit(2) from None
    except Exception as exc:
        _emit({"status": "PENDING", "reason": type(exc).__name__, "remote_write_performed": False})
        raise click.exceptions.Exit(2) from None

    from src.application.services.daily_publication import DailyPublication
    from src.application.services.daily_workflow import DailyWorkflow
    from src.interfaces.cli.live_session_commands import _build_youtube_client_async

    try:
        result = DailyWorkflow(store, _build_youtube_client_async, _emit).activate(
            state["session_id"],
            publication=DailyPublication(store=store, ledger=ledger),
            wait_seconds=0,
            recovery_approval_sha256=package_sha256,
        )
        _emit(result)
        if result.get("api_status") != "VERIFIED":
            raise click.exceptions.Exit(2)
    except click.exceptions.Exit:
        raise
    except Exception as exc:
        # A write could have been interrupted after the binding. Do not claim
        # nothing happened: the durable order and gateway receipts are authoritative.
        _emit(
            {
                "status": "PENDING_RECOVERY_READBACK",
                "session_id": state["session_id"],
                "reason": type(exc).__name__,
                "remote_write_status": "NOT_CONFIRMED",
                "resume": "Retome a mesma sessão, alvo, hash e ordem; não crie outra live.",
            }
        )
        raise click.exceptions.Exit(2) from None


def register(parent: click.Group) -> None:
    parent.add_command(recover_live)
