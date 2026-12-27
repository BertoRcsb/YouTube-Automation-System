"""Recover an interrupted broadcast without rebinding its source session."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_session_store import (
    SAO_PAULO,
    VIDEO_ID,
    DailySessionStore,
    file_lock,
    read_json,
    write_json,
)
from src.application.services.publication.publication_gateway import _readback_field_matches

_FIELDS = (
    "title",
    "description",
    "tags",
    "category_id",
    "default_language",
    "default_audio_language",
)
_SUFFIX = " | FINALIZANDO"


class RecoveryPendingError(RuntimeError):
    """A factual missing/ambiguous proof; never authorizes mutation."""


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _time(value: object) -> datetime:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise RecoveryPendingError("Horário de transmissão não verificado.") from None
    if stamp.tzinfo is None:
        raise RecoveryPendingError("Horário de transmissão sem fuso.")
    return stamp.astimezone(UTC)


def child_id(channel: str, source_session: str, target: str) -> str:
    if not VIDEO_ID.fullmatch(target):
        raise RecoveryPendingError("Informe ID exato da nova live.")
    return (
        "recuperacao-"
        + hashlib.sha256(f"{channel}:{source_session}:{target}".encode()).hexdigest()[:24]
    )


def _package_name(package: dict) -> str:
    canonical = json.dumps(package, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return "live-" + hashlib.sha256(canonical.encode()).hexdigest() + ".json"


def verified_source(
    store: DailySessionStore, ledger: OrderLedger, source_session: str, target: str
) -> tuple[dict, dict, dict]:
    source = store.load(source_session)
    session_dir = store.directory(source_session)
    source_id = source.get("live_id")
    if not isinstance(source_id, str) or not VIDEO_ID.fullmatch(source_id) or source_id == target:
        raise RecoveryPendingError("Fonte e alvo devem ser IDs próprios, explícitos e diferentes.")
    if not source.get("ended_at"):
        raise RecoveryPendingError("Encerre a sessão de origem sem publicar (--so-encerrar).")
    result = source.get("live_result") or {}
    if (
        result.get("status") != "VERIFIED"
        or result.get("live_id") != source_id
        or result.get("video_id") != source_id
        or result.get("binding_persisted_before_write") is not True
        or result.get("metadata_readback_matches") is not True
        or result.get("thumbnail_readback_matches") is not True
    ):
        raise RecoveryPendingError("Readback original de metadados/capa ainda não comprovado.")
    child = child_id(store.channel_id, source_session, target)
    for row in store.all():
        if row["session_id"] in {source_session, child}:
            continue
        if row.get("live_id") == target:
            raise RecoveryPendingError("O alvo já pertence a outra sessão.")
        if (row.get("live_result") or {}).get("status") == "VERIFIED" and _time(
            row["created_at"]
        ) >= _time(source["created_at"]):
            raise RecoveryPendingError("A origem não é a última sessão com readback VERIFIED.")
    raw_path = source.get("live_package")
    if not isinstance(raw_path, str):
        raise RecoveryPendingError("Pacote aprovado da origem ausente.")
    path = Path(raw_path)
    if (
        (session_dir / "packages").is_symlink()
        or path.is_symlink()
        or not path.is_file()
        or path.resolve().parent != (session_dir / "packages").resolve()
    ):
        raise RecoveryPendingError("Pacote da origem fora da sessão autorizada.")
    package = read_json(path)
    digest = _hash(path)
    if (
        path.name != _package_name(package)
        or package.get("session_id") != source_session
        or package.get("channel_id") != store.channel_id
        or package.get("run_id") != source["run_id"]
        or package.get("created_at") != source["created_at"]
        or package.get("local_date") != source["date"]
        or package.get("kind") != "live"
        or source.get("live_api_package_sha256") != digest
        or (package.get("report") or {}).get("status") != "READY_FOR_REVIEW"
    ):
        raise RecoveryPendingError(
            "Revisão aprovada da origem não corresponde ao readback registrado."
        )
    order_id = source.get("live_order")
    if not isinstance(order_id, str):
        raise RecoveryPendingError("Ordem original ausente.")
    try:
        record, raw = ledger.load_package(order_id)
    except Exception:
        raise RecoveryPendingError("Ordem original não confere com o pacote registrado.") from None
    if (
        not record.get("finalized_at")
        or record.get("channel_id") != store.channel_id
        or record.get("target") not in {source_id, "next_live_once"}
        or record.get("payload_sha256") != digest
        or Path(record["package_path"]).resolve() != path.resolve()
        or json.loads(raw) != package
        or set(record.get("operations", ())) != {"metadata", "thumbnail"}
    ):
        raise RecoveryPendingError("Autorização original divergente ou não finalizada.")
    snapshot = session_dir / "snapshots" / f"{order_id}-{source_id}.json"
    if (
        snapshot.is_symlink()
        or not snapshot.is_file()
        or read_json(snapshot).get("channel_id") != store.channel_id
    ):
        raise RecoveryPendingError("Snapshot original próprio ausente.")
    metadata = package.get("metadata")
    if not isinstance(package.get("context"), dict):
        raise RecoveryPendingError("Contexto editorial aprovado ausente.")
    if (
        not isinstance(metadata, dict)
        or set(_FIELDS) - metadata.keys()
        or not isinstance(metadata["title"], str)
        or not isinstance(metadata["description"], str)
        or not isinstance(metadata["tags"], list)
    ):
        raise RecoveryPendingError("Metadados aprovados incompletos.")
    art = package.get("thumbnail_path")
    thumb_hash = package.get("thumbnail_sha256")
    if (
        package.get("thumbnail_policy") != "custom"
        or not isinstance(art, str)
        or not isinstance(thumb_hash, str)
    ):
        raise RecoveryPendingError("Arte aprovada não comprovada.")
    art_path = Path(art)
    if (
        art_path.is_symlink()
        or not art_path.is_file()
        or not 0 < art_path.stat().st_size <= 10 * 1024 * 1024
        or _hash(art_path) != thumb_hash
    ):
        raise RecoveryPendingError("Arte aprovada ausente ou alterada.")
    provenance = {
        "source_session_id": source_session,
        "source_video_id": source_id,
        "source_package_sha256": digest,
        "source_order_id": order_id,
        "source_snapshot_sha256": _hash(snapshot),
        "thumbnail_sha256": thumb_hash,
        "target_video_id": target,
    }
    return source, package, provenance


def recovery_metadata(package: dict, *, finalizando: bool) -> dict:
    metadata = {key: deepcopy(package["metadata"][key]) for key in _FIELDS}
    title = metadata["title"]
    if finalizando and not title.endswith(_SUFFIX):
        title += _SUFFIX
    if not title or len(title) > 100:
        raise RecoveryPendingError("Título aprovado com sufixo excede o limite; não truncamos.")
    metadata["title"] = title
    return metadata


def validate_broadcast_evidence(
    own_channel: str, channel: str, source_rows: object, active: object, provenance: dict
) -> tuple[datetime, datetime, datetime]:
    """Validate only official response values; this parser never authenticates."""
    source_id, target = provenance["source_video_id"], provenance["target_video_id"]
    if own_channel != channel:
        raise RecoveryPendingError("Canal autenticado não corresponde ao proprietário.")
    if (
        not isinstance(source_rows, list)
        or len(source_rows) != 1
        or not isinstance(source_rows[0], dict)
    ):
        raise RecoveryPendingError("Broadcast de origem não confirmado.")
    row = source_rows[0]
    if (
        row.get("broadcast_id") != source_id
        or row.get("channel_id") != channel
        or row.get("life_cycle_status") != "complete"
    ):
        raise RecoveryPendingError("Origem não está encerrada e confirmada como própria.")
    started = _time(row.get("actual_start"))
    ended = _time(row.get("actual_end"))
    if ended <= started or ended > datetime.now(UTC):
        raise RecoveryPendingError("Intervalo remoto da origem inválido.")
    items = (
        active.get("items")
        if isinstance(active, dict) and not active.get("nextPageToken")
        else None
    )
    if not isinstance(items, list) or len(items) != 1:
        raise RecoveryPendingError("Inventário ativo incompleto ou ambíguo.")
    item = items[0]
    if not isinstance(item, dict) or item.get("id") != target:
        raise RecoveryPendingError(
            "A única live ativa não corresponde ao alvo explicitamente autorizado."
        )
    snippet, status = item.get("snippet") or {}, item.get("status") or {}
    if (
        not isinstance(snippet, dict)
        or not isinstance(status, dict)
        or snippet.get("channelId") != channel
        or status.get("lifeCycleStatus") != "live"
        or snippet.get("actualEndTime")
    ):
        raise RecoveryPendingError("Alvo não é uma transmissão própria, ativa e não encerrada.")
    target_start = _time(snippet.get("actualStartTime"))
    if target_start < ended or target_start > datetime.now(UTC):
        raise RecoveryPendingError("Nova transmissão não iniciou após o fim da origem.")
    return started, ended, target_start


def verify_remote_recovery(
    client: Any, api: Any, channel: str, package: dict, provenance: dict
) -> dict:
    """Official authenticated READS only; no listing truncation or date inference."""
    source_id, target = provenance["source_video_id"], provenance["target_video_id"]
    own = asyncio.run(client.get_authenticated_channel())
    if own.youtube_channel_id != channel:
        raise RecoveryPendingError("Canal autenticado não corresponde ao proprietário.")
    source_rows = asyncio.run(client.list_live_broadcasts(broadcast_id=source_id))
    # Access the official list response to verify that no nextPageToken was hidden.
    active = (
        client.service.liveBroadcasts()
        .list(part="id,snippet,status", broadcastStatus="active", maxResults=50)
        .execute()
    )
    started, ended, target_start = validate_broadcast_evidence(
        own.youtube_channel_id, channel, source_rows, active, provenance
    )
    details = api.get_video(source_id)
    remote = details.get("metadata") or {}
    expected = recovery_metadata(package, finalizando=False)
    if details.get("channel_id") != channel or not all(
        _readback_field_matches(remote.get(k), v) for k, v in expected.items() if v is not None
    ):
        raise RecoveryPendingError("Metadados atuais da origem divergem da revisão aprovada.")
    if api.verify_thumbnail(source_id, package["thumbnail_path"]) is not True:
        raise RecoveryPendingError("Capa atual da origem não coincide com a arte aprovada.")
    return {
        "source_actual_start": started.isoformat(),
        "source_actual_end": ended.isoformat(),
        "target_actual_start": target_start.isoformat(),
        "observed_at": datetime.now(UTC).isoformat(),
        "source_metadata_verified": True,
        "source_thumbnail_visual_verified": True,
        "channel_id": channel,
        "source_video_id": source_id,
        "target_video_id": target,
    }


def _child_package(
    source_package: dict, state: dict, provenance: dict, *, finalizando: bool
) -> dict:
    return {
        "channel_id": state["channel_id"],
        "session_id": state["session_id"],
        "run_id": state["session_id"],
        "kind": "live",
        "created_at": state["created_at"],
        "local_date": state["date"],
        "context": deepcopy(source_package["context"]),
        "metadata": recovery_metadata(source_package, finalizando=finalizando),
        "research": deepcopy(source_package.get("research", {})),
        "thumbnail_prompts": deepcopy(source_package.get("thumbnail_prompts", {})),
        "thumbnail_path": state["recovery_art_path"],
        "thumbnail_sha256": provenance["thumbnail_sha256"],
        "thumbnail_policy": "custom",
        "recovery": {**provenance, "finalizando": finalizando},
        "report": {
            "status": "READY_FOR_REVIEW",
            "recovery_provenance": provenance,
            "new_research_performed": False,
        },
    }


def load_recovery_child(
    store: DailySessionStore,
    ledger: OrderLedger,
    source_session: str,
    target: str,
    *,
    expected_sha: str | None = None,
) -> tuple[dict, dict]:
    _, source_package, provenance = verified_source(store, ledger, source_session, target)
    session_id = child_id(store.channel_id, source_session, target)
    state = store.load(session_id)
    recovery = state.get("recovery")
    if (
        not isinstance(recovery, dict)
        or any(recovery.get(key) != value for key, value in provenance.items())
        or type(recovery.get("finalizando")) is not bool
        or state.get("live_id") not in {None, target}
    ):
        raise RecoveryPendingError("Colisão ou revisão de recuperação divergente.")
    package = _child_package(source_package, state, provenance, finalizando=recovery["finalizando"])
    path = Path(state.get("live_package") or "")
    if (
        path != store.directory(session_id) / "packages" / _package_name(package)
        or path.is_symlink()
        or not path.is_file()
        or read_json(path) != package
    ):
        raise RecoveryPendingError("Pacote filho divergente.")
    art = Path(state["recovery_art_path"])
    if (
        art.is_symlink()
        or not art.is_file()
        or art.resolve().parent != (store.directory(session_id) / "art").resolve()
        or _hash(art) != provenance["thumbnail_sha256"]
    ):
        raise RecoveryPendingError("Arte filha divergente.")
    if expected_sha is not None and _hash(path) != expected_sha:
        raise RecoveryPendingError("Hash aprovado não corresponde ao pacote filho.")
    return state, source_package


def create_recovery_child(
    store: DailySessionStore,
    ledger: OrderLedger,
    source_session: str,
    target: str,
    *,
    finalizando: bool,
    preflight: dict,
) -> dict:
    """Local clone; caller must have completed the official preflight."""
    with file_lock(store.root / ".daily-create.lock"):
        source, source_package, provenance = verified_source(store, ledger, source_session, target)
        if any(
            preflight.get(k) != v
            for k, v in {
                "channel_id": store.channel_id,
                "source_video_id": provenance["source_video_id"],
                "target_video_id": target,
                "source_metadata_verified": True,
                "source_thumbnail_visual_verified": True,
            }.items()
        ):
            raise RecoveryPendingError("Preflight remoto não vinculado à origem e alvo.")
        elapsed = datetime.now(UTC) - _time(preflight.get("observed_at"))
        if elapsed.total_seconds() < 0 or elapsed.total_seconds() > 120:
            raise RecoveryPendingError("Preflight remoto expirado.")
        session_id = child_id(store.channel_id, source_session, target)
        directory = store.directory(session_id)
        if directory.exists():
            state, _ = load_recovery_child(store, ledger, source_session, target)
            if state["recovery"]["finalizando"] != finalizando:
                raise RecoveryPendingError(
                    "Recuperação já preparada com outro título; não sobrescrevemos."
                )
            return state
        for row in store.all():
            if not row.get("ended_at"):
                raise RecoveryPendingError("Outra sessão está aberta; concilie antes de recuperar.")
        now = datetime.now(UTC)
        art = Path(source_package["thumbnail_path"])
        suffix = art.suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise RecoveryPendingError("Formato da arte aprovada não reconhecido.")
        state = {
            "session_id": session_id,
            "channel_id": store.channel_id,
            "run_id": session_id,
            "phase": "PREPARED",
            "status": "PREPARED",
            "version": 2,
            "date": now.astimezone(SAO_PAULO).date().isoformat(),
            "created_at": now.isoformat(),
            "context": deepcopy(source_package["context"]),
            "sources": [],
            "references": [],
            "candidates": {},
            "formats": {},
            "steps": [],
            "temporary_artifacts": [],
            "recovery": {**provenance, "finalizando": finalizando},
            "recovery_preflight": deepcopy(preflight),
            "recovery_art_path": str(directory / "art" / ("approved-cover" + suffix)),
        }
        child = _child_package(source_package, state, provenance, finalizando=finalizando)
        state["live_package"] = str(directory / "packages" / _package_name(child))
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=store.root) as temp:
            stage = Path(temp) / "session"
            stage.mkdir()
            stage_art = stage / "art" / Path(state["recovery_art_path"]).name
            stage_art.parent.mkdir()
            stage_art.write_bytes(art.read_bytes())
            if _hash(stage_art) != provenance["thumbnail_sha256"]:
                raise RecoveryPendingError("Arte mudou durante a cópia.")
            write_json(stage / "packages" / _package_name(child), child)
            write_json(stage / "daily.json", state)
            if directory.exists():
                raise RecoveryPendingError("Colisão concorrente de sessão.")
            os.rename(stage, directory)
        return store.load(session_id)
