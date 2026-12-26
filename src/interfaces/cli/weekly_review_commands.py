"""Local intake of explicit owner source review (spec 033)."""

import json
import os
import re
from pathlib import Path

import click

from src.application.services.channel_profile import expected_channel_id
from src.application.services.daily_session_store import (
    SESSION_ID,
    VIDEO_ID,
    DailySessionError,
    DailySessionStore,
)
from src.application.services.weekly_compilation_runtime import record_weekly_source_review


@click.command("registrar-revisao-semanal")
@click.argument("session_id")
@click.option(
    "--provenance",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Artefato separado da captura/exportacao original, no diretorio autorizado.",
)
@click.option(
    "--capture-kind", required=True, type=click.Choice(["original_capture", "official_export"])
)
@click.option(
    "--format-reference", required=True, help="Referencia concreta do formato nativo no artefato."
)
@click.option(
    "--review",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="JSON com session_id, live_id, source_sha256 e segments (start/end segundos, reason).",
)
@click.option(
    "--owner-confirmed",
    is_flag=True,
    help="Somente o dono: atesto a origem nativa sem upscale e a revisao visual/sonora de cada trecho.",
)
def register_weekly_review(
    session_id, provenance, capture_kind, format_reference, review, owner_confirmed
):
    """Registre evidencia fornecida pelo dono; nenhuma publicacao ou download."""
    if not owner_confirmed:
        raise click.ClickException(
            "Atestacao explicita do dono obrigatoria; nao usar automaticamente."
        )
    try:
        if not SESSION_ID.fullmatch(session_id) or review.is_symlink():
            raise DailySessionError("ID de sessao ou arquivo de revisao invalido.")
        data = json.loads(review.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("session_id") != session_id
            or not isinstance(data.get("live_id"), str)
            or not VIDEO_ID.fullmatch(data["live_id"])
            or not isinstance(data.get("source_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", data["source_sha256"])
            or not isinstance(data.get("segments"), list)
            or not data["segments"]
        ):
            raise DailySessionError(
                "Revisao deve identificar a sessao, live, SHA-256 da fonte e trechos."
            )
        storage = Path(os.getenv("STORAGE_PATH", "storage")).resolve()
        store = DailySessionStore(storage / "live_sessions", expected_channel_id())
        evidence = record_weekly_source_review(
            store,
            session_id,
            provenance_path=provenance,
            capture_kind=capture_kind,
            format_reference=format_reference,
            segments=data["segments"],
            owner_confirmed=True,
            expected_live_id=data["live_id"],
            expected_source_sha256=data["source_sha256"],
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    click.echo(
        json.dumps(
            {
                "status": "OWNER_REVIEW_RECORDED",
                "session_id": session_id,
                "source_sha256": evidence["source_sha256"],
                "receipt_sha256": evidence["receipt_sha256"],
                "provenance": "owner_attested_not_independently_proven",
                "remote_writes": 0,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def register(group):
    group.add_command(register_weekly_review)
