"""Local-only editorial preparation of independently recorded gameplay (spec 033/RF06).

An explicitly reviewed evidence receipt binds the original recording/export to its
hash, channel and, when supplied, video ID. Dimensions alone cannot prove native
resolution. No acquisition, AI/network calls, live-session or publication state.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from pathlib import Path

from src.application.services.channel_links import ensure_links_block
from src.application.services.daily_chapters import write_chapters
from src.application.services.daily_optimize import _sha256, validate_metadata
from src.application.services.daily_research import _tag_cost
from src.application.services.daily_seo import build_media_metadata
from src.application.services.daily_session_store import VIDEO_ID, write_json
from src.application.services.natural_text import is_detector_text
from src.infrastructure.video.binaries import media_binary
from src.infrastructure.video.ffprobe import FFProbeWrapper


class RecordedGameplayError(ValueError):
    """A required local preparation gate failed."""


def _text(value, field, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise RecordedGameplayError(f"Evidencia ausente/invalida: {field}.")
    result = " ".join(value.split())
    if is_detector_text(result):
        raise RecordedGameplayError(f"Texto tecnico nao comprova a cena: {field}.")
    return result


def _number(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RecordedGameplayError(f"Numero invalido: {field}.")
    return value


def _verify_full_decode(source: Path) -> None:
    """Decode both mandatory streams end to end; no samples or output file."""
    subprocess.run(
        [
            media_binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-err_detect",
            "explode",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=7200,
    )


def prepare_recorded_gameplay(
    *,
    source: Path,
    receipt: dict,
    profile,
    channel_id: str,
    output_root: Path,
    video_id: str | None = None,
) -> dict:
    """Create a non-publishable local package, or raise an explicit blocker."""
    if (
        not isinstance(channel_id, str)
        or not channel_id.strip()
        or getattr(profile, "channel_id", None) != channel_id
    ):
        raise RecordedGameplayError("Canal autorizado ausente ou divergente.")
    if video_id is not None and not VIDEO_ID.fullmatch(video_id):
        raise RecordedGameplayError("ID de video invalido.")
    if not isinstance(receipt, dict) or receipt.get("schema") != 1:
        raise RecordedGameplayError("Recibo de evidencia schema 1 obrigatorio.")
    if (
        receipt.get("channel_id") != channel_id
        or receipt.get("video_id") != video_id
        or receipt.get("content_kind") != "recorded_gameplay"
        or receipt.get("owner_authorized_source") is not True
        or receipt.get("reviewed_visual_audio") is not True
    ):
        raise RecordedGameplayError(
            "Fonte independente, alvo e revisao audiovisual devem estar atestados."
        )
    reviewer = _text(receipt.get("reviewed_by"), "reviewed_by", 100)
    provenance = receipt.get("provenance")
    if (
        provenance not in ("original_capture", "official_export")
        or (video_id is not None and provenance != "official_export")
        or receipt.get("native_no_upscale") is not True
    ):
        raise RecordedGameplayError(
            "Exija captura original/exportacao oficial nativa, sem upscale."
        )

    source = source.resolve()
    if not source.is_file():
        raise RecordedGameplayError("Arquivo local autorizado nao encontrado.")
    digest = _sha256(source)
    if receipt.get("source_sha256") != digest:
        raise RecordedGameplayError("SHA-256 da fonte nao corresponde ao recibo.")
    try:
        media = FFProbeWrapper.probe_video(str(source))
        if (
            media.width < 1920
            or media.height < 1080
            or media.width < media.height
            or not media.has_audio
            or not math.isfinite(media.duration_seconds)
            or media.duration_seconds <= 0
            or not math.isfinite(media.fps)
            or media.fps <= 0
        ):
            raise RecordedGameplayError(
                "Gameplay requer paisagem 1080p nativa ou superior, audio e duracao."
            )
        native = receipt.get("native_format")
        if not isinstance(native, dict) or (
            _number(native.get("width"), "native_format.width") != media.width
            or _number(native.get("height"), "native_format.height") != media.height
            or abs(_number(native.get("fps"), "native_format.fps") - media.fps) > 0.01
        ):
            raise RecordedGameplayError("Resolucao/FPS nativo atestado diverge do arquivo.")
        _verify_full_decode(source)
    except RecordedGameplayError:
        raise
    except Exception as exc:
        raise RecordedGameplayError(
            f"Arquivo nao passou no probe/decodificacao: {type(exc).__name__}."
        ) from exc

    game = _text(receipt.get("game"), "game", 100)
    hook = _text(receipt.get("hook"), "hook", 65)
    observations = receipt.get("observations")
    if not isinstance(observations, list) or len(observations) < 2 or len(observations) > 30:
        raise RecordedGameplayError("Informe de 2 a 30 observacoes reais com timecodes.")
    events = []
    for row in observations:
        if not isinstance(row, dict):
            raise RecordedGameplayError("Observacao invalida.")
        start = _number(row.get("start"), "observation.start")
        end = _number(row.get("end"), "observation.end")
        if not 0 <= start < end <= media.duration_seconds:
            raise RecordedGameplayError("Timecode fora do arquivo.")
        events.append(
            {
                "timestamp": start,
                "end": end,
                "description": _text(row.get("description"), "observation.description"),
            }
        )
    events.sort(key=lambda row: row["timestamp"])
    if len({row["description"].casefold() for row in events}) < 2:
        raise RecordedGameplayError("Faltam observacoes distintas.")
    hook_event = next(
        (row for row in events if hook.casefold() in row["description"].casefold()), None
    )
    if hook_event is None:
        raise RecordedGameplayError("O gancho deve constar de uma observacao real.")

    # Reuse the established media SEO builder, not a daily/live package.
    _, _, candidates = build_media_metadata(
        game=game, moment={"factual_summary": hook}, research={}, kind="gameplay"
    )
    title = f"{hook} | {game} {profile.platform}"
    if not title.strip() or len(title.encode("utf-8")) > 100:
        raise RecordedGameplayError(
            "Gancho/jogo/plataforma excedem limite de titulo; encurte o gancho."
        )
    # Only retain keywords that are directly evidenced or format/profile descriptors.
    fields = " ".join(
        [
            game,
            profile.platform,
            profile.signature,
            "gameplay",
            *[row["description"] for row in events],
        ]
    ).casefold()
    # Reviewed, optional search terms enrich SEO without inventing features/themes.
    search_terms = receipt.get("search_terms", [])
    if not isinstance(search_terms, list) or len(search_terms) > 100:
        raise RecordedGameplayError("search_terms deve ser uma lista de ate 100 termos.")
    evidence_tokens = set(re.findall(r"\w+", fields))
    tags: list[str] = []
    for term in [
        game,
        f"{game} {profile.platform}",
        f"{game} gameplay",
        profile.name,
        profile.community,
        "gameplay",
        *search_terms,
        *candidates,
    ]:
        if not isinstance(term, str):
            raise RecordedGameplayError("Termo de pesquisa invalido.")
        tag = " ".join(term.split()).casefold()
        tokens = set(re.findall(r"\w+", tag))
        if (
            tag
            and len(tag) <= 100
            and tokens
            and tokens.issubset(evidence_tokens)
            and tag not in tags
            and _tag_cost([*tags, tag]) <= 500
        ):
            tags.append(tag)
    description = (
        f"{hook}.\n\nGameplay gravada de {game} no {profile.platform} por {profile.signature}.\n\n"
        + "\n".join(row["description"] for row in events)
        + "\n\nQual foi sua impressao? Comente e acompanhe o canal."
    )

    # Package directory is isolated from daily sessions/weekly manifests/optimizations.
    receipt_digest = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    binding = hashlib.sha256(
        f"{channel_id}|{video_id}|{digest}|{receipt_digest}|{profile.signature}|{profile.platform}".encode()
    ).hexdigest()
    workdir = output_root.resolve() / binding
    if workdir.is_symlink():
        raise RecordedGameplayError("Diretorio de pacote invalido.")
    workdir.mkdir(parents=True, exist_ok=True)
    chapters = write_chapters(
        workdir / "chapters.txt",
        source_sha256=digest,
        media_sha256=digest,
        media_duration=media.duration_seconds,
        analysis={},
        semantic_events=events,
    )
    if chapters.get("status") != "READY":
        raise RecordedGameplayError(
            "Capitulos sem tres marcas verificaveis com intervalos adequados."
        )
    block = Path(chapters["text_path"]).read_text(encoding="utf-8").strip()
    description += f"\n\nCAPITULOS\n{block}"
    if "j4ckass" in profile.signature.casefold():
        description = ensure_links_block(description)
    validate_metadata(title, description, tags)
    if block not in description:
        raise RecordedGameplayError("Descricao excedeu limite; capitulos nao preservados.")
    if _sha256(source) != digest:
        raise RecordedGameplayError("Fonte mudou durante o preparo.")

    package = {
        "schema": 1,
        "status": "READY_FOR_REVIEW",
        "kind": "recorded_gameplay",
        "package_id": binding,
        "channel_id": channel_id,
        "video_id": video_id,
        "source": {
            "path": str(source),
            "sha256": digest,
            "provenance": provenance,
            "provenance_evidence": "owner_attestation",
            "native_format": {key: native[key] for key in ("width", "height", "fps")},
            "native_format_evidence": "owner_attestation",
            "native_no_upscale_attested": True,
            "native_no_upscale_technically_verified": False,
            "measured_format": {"width": media.width, "height": media.height, "fps": media.fps},
            "duration_seconds": media.duration_seconds,
            "has_audio": media.has_audio,
            "full_decode_verified": True,
            "ownership_evidence": "owner_attestation",
            "remote_ownership_verified": False,
        },
        "content_evidence": {
            "receipt_sha256": receipt_digest,
            "reviewed_by": reviewer,
            "observations": events,
            "search_terms_reviewed": search_terms,
        },
        "title": title,
        "description": description,
        "tags": tags,
        "chapters": chapters,
        "thumbnail_prompt": (
            f"Miniatura 1280x720 de {game} ({profile.platform}), para gameplay gravada de "
            f"{profile.signature}. Use um frame real no intervalo {hook_event['timestamp']:.2f}-"
            f"{hook_event['end']:.2f}s: {hook_event['description']}. Texto curto: {hook}. "
            "Sem selo AO VIVO, sem HUD, sem inventar resultado ou cena."
        ),
        "thumbnail_status": "PROMPT_REVIEW_REQUIRED",
        "publication_authorized": False,
        "remote_writes": 0,
        "next_action": "Revisar pacote e capa; para video existente, conferir propriedade via fluxo oficial antes de alterar.",
    }
    path = workdir / "package.json"
    write_json(path, package)
    return {"status": package["status"], "package_path": str(path), "package": package}
