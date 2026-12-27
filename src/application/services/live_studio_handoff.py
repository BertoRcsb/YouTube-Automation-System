"""Live Studio handoff: local evidence, separate from API write authorization."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard

from src.application.services.daily_session_store import SAO_PAULO, VIDEO_ID, DailySessionError

_DETAILS = {
    "game": "Conferir jogo da sessão na categoria Jogos.",
    "playlists": "Verificar playlists existentes e vínculo; não inventar playlist.",
    "comments": "Conferir configuração de comentários; preservar sem ordem exata.",
    "language": "Conferir idiomas atuais de vídeo e áudio; preservar sem ordem exata.",
    "automatic_chapters": "Conferir opção de capítulos automáticos (não afirmar capítulos criados).",
    "embedding": "Conferir permissão de incorporação; preservar sem ordem exata.",
    "altered_content": "Conferir declaração de conteúdo alterado conforme evidência; não supor.",
}
_NAVIGATION = {
    "card": "Escolher transição factual e vídeo/playlist própria verificada; 0–2 cards.",
    "end_screen": "Tela final com inscrição e vídeo/playlist pertinente, últimos 5–20s.",
}


def _package_digest(state: dict) -> tuple[str | None, dict]:
    path = state.get("live_package")
    if not isinstance(path, str):
        return None, {}
    target = Path(path)
    if (
        not target.is_file()
        or target.is_symlink()
        or target.parent.is_symlink()
        or target.parent.name != "packages"
        or target.parent.parent.name != state["session_id"]
    ):
        return None, {}
    raw = target.read_bytes()
    package = json.loads(raw)
    if not isinstance(package, dict):
        return None, {}
    if (
        package.get("session_id") != state["session_id"]
        or package.get("channel_id") != state["channel_id"]
    ):
        return None, {}
    return hashlib.sha256(raw).hexdigest(), package


def _bound(state: dict) -> dict:
    live_id = state.get("live_id")
    if not isinstance(live_id, str) or not VIDEO_ID.fullmatch(live_id):
        live_id = None
    return {
        "session_id": state["session_id"],
        "channel_id": state["channel_id"],
        "video_id": live_id,
    }


def _evidence_matches(directory: Path, receipt: dict) -> bool:
    filename = receipt.get("evidence_file")
    if not isinstance(filename, str) or Path(filename).is_absolute():
        return False
    evidence = directory / filename
    root = directory / "studio-evidence"
    try:
        return (
            not root.is_symlink()
            and not evidence.is_symlink()
            and evidence.is_file()
            and evidence.resolve().is_relative_to(root.resolve())
            and 0 < evidence.stat().st_size <= 20 * 1024 * 1024
            and hashlib.sha256(evidence.read_bytes()).hexdigest() == receipt.get("evidence_sha256")
        )
    except OSError:
        return False


def _receipt_current(receipt: Any, target: dict, revision: str | None, stage: str) -> bool:
    return (
        isinstance(receipt, dict)
        and revision is not None
        and receipt.get("target") == target
        and receipt.get("package_sha256") == revision
        and receipt.get("stage") == stage
    )


def _stage(state: dict, target: dict) -> str:
    if state.get("ended_at"):
        return "LIVE_ENDED"
    if target["video_id"] and state.get("phase") == "LIVE_ACTIVE":
        return "LIVE_ACTIVE"
    return "PREPARATION"


def build_live_studio_handoff(state: dict) -> dict:
    """Pure except reading the local package; no browser or remote API call."""
    target = _bound(state)
    revision, package = _package_digest(state)
    stage = _stage(state, target)
    evidence_directory = Path(state["live_package"]).parent.parent if revision else None
    prior = state.get("live_studio_receipts", {})
    receipts = prior if isinstance(prior, dict) else {}
    result = state.get("live_result") or {}
    result_bound = (
        isinstance(result, dict)
        and target["video_id"] is not None
        and (result.get("video_id") or result.get("live_id")) == target["video_id"]
    )
    # The prior gateway receipt binds the exact applied package only if the
    # workflow recorded its digest at the time of successful application.
    api_bound = (
        result_bound and revision is not None and state.get("live_api_package_sha256") == revision
    )
    binding = state.get("live_studio_binding") or {}
    target_receipt = receipts.get("target_verification")
    target_proof = (
        "AUTHENTICATED_API_BINDING"
        if result_bound and result.get("binding_persisted_before_write") is True
        else "AUTHENTICATED_BROADCAST_RESOLUTION"
        if isinstance(binding, dict)
        and binding.get("target") == target
        and binding.get("session_date") == state.get("date")
        and binding.get("method") == "AUTHENTICATED_BROADCAST_RESOLUTION"
        and binding.get("actual_start")
        else None
    )
    if (
        target_proof is None
        and isinstance(target_receipt, dict)
        and _receipt_current(target_receipt, target, revision, stage)
        and evidence_directory is not None
        and _evidence_matches(evidence_directory, target_receipt)
        and target_receipt.get("outcome") == "READBACK_MATCHED"
    ):
        target_proof = "MANUAL_READBACK_RECORDED_NOT_AUTHENTICATED"
    steps = []
    processing_evidence_sha256 = None

    def task(name: str, route: str, status: str, reason: str, *, expected: Any = None) -> None:
        if target["video_id"] and target_proof is None and name != "target_verification":
            status, reason = (
                "WAITING_TARGET_VERIFICATION",
                "Confirme canal, vídeo e data da sessão antes de operar Studio.",
            )
        suffix = "editor" if name in _NAVIGATION else "edit"
        step = {
            "operation": name,
            "route": route,
            "status": status,
            "reason": reason,
            "expected": expected,
            "studio_url": f"https://studio.youtube.com/video/{target['video_id']}/{suffix}"
            if target["video_id"] and (target_proof or name == "target_verification")
            else None,
        }
        receipt = receipts.get(name)
        # Detail readbacks recorded while the live was active remain historical,
        # but must be reopened for the replay if the stage changed.
        if (
            isinstance(receipt, dict)
            and status
            not in {
                "WAITING_LIVE_ID",
                "WAITING_TARGET_VERIFICATION",
                "DEFERRED_LIVE_ACTIVE",
                "AWAITING_PROCESSING_EVIDENCE",
                "NOT_APPLICABLE_VERIFIED",
            }
            and _receipt_current(receipt, target, revision, stage)
            and (
                name not in _NAVIGATION
                or (
                    processing_evidence_sha256 is not None
                    and receipt.get("processing_evidence_sha256") == processing_evidence_sha256
                )
            )
            and evidence_directory is not None
            and _evidence_matches(evidence_directory, receipt)
        ):
            step["readback"] = receipt
            if receipt.get("outcome") == "READBACK_MATCHED":
                step["status"] = "ASSISTED_READBACK_RECORDED"
            elif receipt.get("outcome") == "CONTROL_UNAVAILABLE":
                step["status"] = "BLOCKED_OBSERVED"
        steps.append(step)

    if target["video_id"] and target_proof not in {
        "AUTHENTICATED_API_BINDING",
        "AUTHENTICATED_BROADCAST_RESOLUTION",
    }:
        task(
            "target_verification",
            "STUDIO_ASSISTED",
            "PENDING_REVIEW",
            "Conferir conta dona, ID da live e data/hora de início observados; registro manual não autentica a API.",
        )
    metadata = package.get("metadata") or {}
    gateway_metadata = {
        key: metadata[key]
        for key in (
            "title",
            "description",
            "tags",
            "category_id",
            "default_language",
            "default_audio_language",
        )
        if metadata.get(key) is not None
    }
    waiting = "WAITING_LIVE_ID" if not target["video_id"] else "PENDING_REVIEW"
    metadata_verified = api_bound and result.get("metadata_readback_matches") is True
    thumbnail_verified = api_bound and result.get("thumbnail_readback_matches") is True
    task(
        "metadata",
        "API",
        "API_READBACK_VERIFIED" if metadata_verified else waiting,
        "Título, descrição, tags e categoria: somente declarar salvo após readback do pacote.",
        expected=gateway_metadata,
    )
    task(
        "thumbnail",
        "API_OR_STUDIO_ASSISTED",
        "API_READBACK_VERIFIED" if thumbnail_verified else waiting,
        "Arte customizada aprovada e salva; manter capa atual não prova aplicação de nova thumbnail.",
        expected={
            "sha256": package.get("thumbnail_sha256"),
            "policy": package.get("thumbnail_policy"),
        },
    )
    for name, instruction in _DETAILS.items():
        expected = state.get("context", {}).get("game") if name == "game" else None
        task(name, "STUDIO_ASSISTED", waiting, instruction, expected=expected)

    processing_receipt = receipts.get("replay_processing")
    processing = None
    if (
        stage == "LIVE_ENDED"
        and target_proof is not None
        and isinstance(processing_receipt, dict)
        and _receipt_current(processing_receipt, target, revision, stage)
        and evidence_directory is not None
        and _evidence_matches(evidence_directory, processing_receipt)
        and processing_receipt.get("outcome") == "READBACK_MATCHED"
    ):
        processing = processing_receipt.get("reopened")
        if isinstance(processing, dict) and processing.get("processing_status") == "succeeded":
            processing_evidence_sha256 = hashlib.sha256(
                json.dumps(processing_receipt, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
    if stage == "LIVE_ENDED":
        task(
            "replay_processing",
            "STUDIO_ASSISTED",
            "PENDING_REVIEW" if target["video_id"] else "WAITING_LIVE_ID",
            "Reabrir VOD exato no Studio e conferir processamento, duração e classificação infantil.",
        )
    processed = isinstance(processing, dict) and processing.get("processing_status") == "succeeded"
    if isinstance(processing, dict) and not processed:
        steps[-1]["status"] = (
            "PROCESSING_PENDING"
            if processing.get("processing_status") == "processing"
            else "PROCESSING_FAILED"
        )
        steps[-1]["reason"] = (
            "Reprocessamento/estado do VOD precisa ser rechecado; não habilita navegação."
        )
    for name, instruction in _NAVIGATION.items():
        if stage != "LIVE_ENDED":
            status = "DEFERRED_LIVE_ACTIVE" if stage == "LIVE_ACTIVE" else "WAITING_LIVE_ID"
            reason = "Aguardar encerramento e processamento do VOD; não forçar editor durante transmissão."
        elif not processed:
            status, reason = (
                "AWAITING_PROCESSING_EVIDENCE",
                "Confirmar processamento do replay no Studio antes de tentar.",
            )
        elif isinstance(processing, dict) and (
            processing.get("made_for_kids") is True
            or (name == "end_screen" and processing["duration_seconds"] < 25)
        ):
            status, reason = (
                "NOT_APPLICABLE_VERIFIED",
                "Ineligibilidade constatada no readback do replay.",
            )
        else:
            status, reason = "PENDING_REVIEW", instruction
        task(name, "STUDIO_ASSISTED", status, reason)
    done = {"API_READBACK_VERIFIED", "ASSISTED_READBACK_RECORDED", "NOT_APPLICABLE_VERIFIED"}
    pending = [step["operation"] for step in steps if step["status"] not in done]
    return {
        "target": target,
        "stage": stage,
        "package_sha256": revision,
        "status": "STUDIO_ASSISTED_PENDING" if pending else "STUDIO_ASSISTED_READBACK_RECORDED",
        "ready_for_full_application": not pending,
        "all_required_evidence_recorded": not pending,
        "remote_studio_verified": False,
        "target_proof": target_proof,
        "processing_evidence_sha256": processing_evidence_sha256,
        "replay_processing_observed": processing,
        "api_status": result.get("status")
        if api_bound
        else (
            "HISTORICAL_VERIFIED" if result_bound and result.get("status") == "VERIFIED" else None
        ),
        "operations": steps,
        "pending": pending,
        "next_action": (
            "Aguardar live ativa e confirmar ID do canal/vídeo."
            if not target["video_id"]
            else "Executor/dono: abra a URL exata, confira controles e valores; só aplique mudanças autorizadas por campo, salve, reabra e registre receipt com evidência local."
        ),
        "receipt_command": f"daily 'status da live' --session-id {state['session_id']} --studio-receipt <arquivo.json>",
    }


def _valid_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_navigation(op: str, value: Any, target: dict, duration: float) -> None:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("elements"), list)
        or not _valid_number(duration)
        or duration <= 0
    ):
        raise DailySessionError("Navegação exige elementos e duração confirmada.")
    elements = value["elements"]
    if op == "card":
        if len(elements) > 2:
            raise DailySessionError("Cards: máximo dois elementos.")
        if not elements:
            if (
                not isinstance(value.get("zero_cards_reason"), str)
                or not value["zero_cards_reason"].strip()
            ):
                raise DailySessionError("Zero cards exige motivo factual registrado.")
            return
    elif len(elements) != 2 or duration < 25:
        raise DailySessionError("Tela final requer inscrição e destino relevante, em VOD elegível.")
    kinds = []
    for element in elements:
        if not isinstance(element, dict):
            raise DailySessionError("Elemento de navegação inválido.")
        kind = element.get("type")
        allowed = {"video", "playlist"} if op == "card" else {"video", "playlist", "subscribe"}
        if kind not in allowed:
            raise DailySessionError("Tipo de elemento inválido.")
        kinds.append(kind)
        seconds = element.get("time_seconds")
        if not _valid_number(seconds) or not 0 <= seconds < duration:
            raise DailySessionError("Tempo de navegação fora da duração observada.")
        if op == "end_screen":
            end = element.get("end_seconds")
            if (
                not _valid_number(end)
                or not duration - 20 <= seconds < end <= duration
                or not 5 <= end - seconds <= 20
            ):
                raise DailySessionError("Tela final deve ocupar 5–20s nos últimos 20s.")
        destination = element.get("destination_id")
        observed = element.get("destination_readback")
        if (
            not isinstance(destination, str)
            or not isinstance(observed, dict)
            or observed.get("id") != destination
            or observed.get("channel_id") != target["channel_id"]
        ):
            raise DailySessionError(
                "Destino próprio precisa ter ID e canal constatados no readback."
            )
        if kind == "video" and (
            not VIDEO_ID.fullmatch(destination) or destination == target["video_id"]
        ):
            raise DailySessionError("Destino de vídeo inválido ou auto-referência.")
        if kind == "playlist" and (
            not destination.strip() or any(char.isspace() for char in destination)
        ):
            raise DailySessionError("ID de playlist inválido.")
        if kind == "subscribe" and destination != target["channel_id"]:
            raise DailySessionError("Inscrição deve apontar para o próprio canal.")
    if op == "end_screen" and (
        kinds.count("subscribe") != 1 or not any(kind in {"video", "playlist"} for kind in kinds)
    ):
        raise DailySessionError("Tela final deve conter inscrição e destino relevante.")


def record_live_studio_receipt(state: dict, directory: Path, receipt: dict) -> dict:
    """Validate a local operator readback, never infer a remote mutation.

    The evidence file is required, confined to this session, and hash verified.
    This records assisted evidence rather than representing API or RPA proof.
    """
    handoff = build_live_studio_handoff(state)
    target, revision, stage = handoff["target"], handoff["package_sha256"], handoff["stage"]
    if not target["video_id"] or not _receipt_current(receipt, target, revision, stage):
        raise DailySessionError("Receipt Studio não corresponde ao alvo, etapa e revisão exatos.")
    op = receipt.get("operation")
    planned = next((item for item in handoff["operations"] if item["operation"] == op), None)
    if planned is None or planned["status"] in {
        "WAITING_LIVE_ID",
        "WAITING_TARGET_VERIFICATION",
        "DEFERRED_LIVE_ACTIVE",
        "AWAITING_PROCESSING_EVIDENCE",
        "NOT_APPLICABLE_VERIFIED",
    }:
        raise DailySessionError("Operação Studio não elegível nesta etapa.")
    if receipt.get("outcome") not in {"READBACK_MATCHED", "CONTROL_UNAVAILABLE"}:
        raise DailySessionError("Receipt Studio sem resultado observado.")
    try:
        observed = datetime.fromisoformat(receipt["observed_at"])
        if observed.tzinfo is None or observed > datetime.now(UTC):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise DailySessionError("Receipt Studio exige horário observado com fuso.") from None
    if not _evidence_matches(directory, receipt):
        raise DailySessionError("Evidência Studio ausente, fora da sessão ou hash divergente.")
    before, expected, reopened = (receipt.get(key) for key in ("before", "expected", "reopened"))
    outcome = receipt["outcome"]
    if outcome == "READBACK_MATCHED":
        if (
            expected is None
            or isinstance(expected, bool)
            or expected != receipt.get("after")
            or expected != reopened
        ):
            raise DailySessionError(
                "Readback Studio deve confirmar valor exato após salvar e reabrir."
            )
        if op == "target_verification":
            try:
                start_time = datetime.fromisoformat(expected["actual_start"])
                if (
                    expected.get("channel_id") != target["channel_id"]
                    or expected.get("video_id") != target["video_id"]
                    or expected.get("session_date") != state["date"]
                    or start_time.tzinfo is None
                    or start_time.astimezone(SAO_PAULO).date().isoformat() != state["date"]
                    or start_time > datetime.now(UTC)
                ):
                    raise ValueError
            except (KeyError, TypeError, ValueError, AttributeError):
                raise DailySessionError(
                    "Readback do alvo exige canal, ID e data/início da sessão exatos."
                ) from None
        if op == "game" and (not isinstance(expected, str) or not expected.strip()):
            raise DailySessionError("Jogo exige nome observado.")
        if op == "playlists" and (
            not isinstance(expected, list)
            or any(not isinstance(item, str) or not item.strip() for item in expected)
        ):
            raise DailySessionError("Playlists exigem IDs observados.")
        if op in {
            "comments",
            "language",
            "automatic_chapters",
            "embedding",
            "altered_content",
        } and (not isinstance(expected, dict) or not expected):
            raise DailySessionError("Configuração Studio exige campos e valores observados.")
        if op in {"automatic_chapters", "embedding"} and type(expected.get("enabled")) is not bool:
            raise DailySessionError("Configuração Studio exige estado enabled explícito.")
        if op == "game" and planned["expected"] is not None and expected != planned["expected"]:
            raise DailySessionError("Jogo do readback diverge da sessão.")
        if op == "metadata" and planned["expected"] != expected:
            raise DailySessionError("Metadados do readback divergem do pacote.")
        if op == "thumbnail":
            sha = (planned["expected"] or {}).get("sha256")
            if (
                not sha
                or not isinstance(expected, dict)
                or expected.get("local_art_sha256") != sha
                or not isinstance(expected.get("visual_readback"), str)
                or not expected["visual_readback"].strip()
            ):
                raise DailySessionError("Capa exige arte aprovada e readback correspondente.")
        if op == "replay_processing":
            duration = expected.get("duration_seconds") if isinstance(expected, dict) else None
            if (
                not isinstance(expected, dict)
                or expected.get("processing_status") not in {"succeeded", "processing", "failed"}
                or type(expected.get("made_for_kids")) is not bool
                or isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise DailySessionError("Readback de processamento incompleto.")
        if before != expected and op not in {"replay_processing", "target_verification"}:
            approval = receipt.get("approval")
            if (
                not isinstance(approval, dict)
                or approval.get("target") != target
                or approval.get("operation") != op
                or approval.get("expected") != expected
                or not isinstance(approval.get("owner_order"), str)
                or not approval["owner_order"].strip()
            ):
                raise DailySessionError("Mudança Studio exige ordem exata registrada por operação.")
    elif not isinstance(receipt.get("reopened"), dict) or not receipt["reopened"].get(
        "disabled_reason"
    ):
        raise DailySessionError("Controle indisponível exige motivo observado ao reabrir.")
    if op in _NAVIGATION:
        if (
            not handoff["processing_evidence_sha256"]
            or receipt.get("processing_evidence_sha256") != handoff["processing_evidence_sha256"]
        ):
            raise DailySessionError(
                "Recibo de navegação exige vínculo à evidência atual de processamento."
            )
        if outcome == "READBACK_MATCHED":
            processing = handoff["replay_processing_observed"]
            _validate_navigation(op, expected, target, processing["duration_seconds"])
    saved = {
        key: receipt.get(key)
        for key in (
            "target",
            "package_sha256",
            "stage",
            "operation",
            "outcome",
            "observed_at",
            "evidence_file",
            "evidence_sha256",
            "before",
            "expected",
            "after",
            "reopened",
            "approval",
            "processing_evidence_sha256",
        )
    }
    state.setdefault("live_studio_receipts", {})[op] = saved
    handoff = build_live_studio_handoff(state)
    state["live_studio"] = handoff
    return handoff
