"""`otimizar o vídeo <id|link>`: evidence-based metadata optimization of an own video.

Works for private, unlisted and public videos (OAuth owner lookup). The package is
built from the real content (transcript/moments of the actual media), channel
research and the current metadata; the owner's order then authorizes only the
metadata write for that exact video. Visibility is never changed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.application.services.channel_links import ensure_links_block, has_links
from src.application.services.daily_chapters import write_chapters
from src.application.services.daily_research import _tag_cost
from src.application.services.daily_seo import build_media_metadata
from src.application.services.natural_text import check_natural, is_detector_text

TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5_000
TAG_LIMIT = 500
GENERIC_MARKERS = ("atividade registrada",)
# `--so-titulo`: a descrição publicada precisa ter pelo menos isso para servir de evidência.
TITLE_ONLY_MIN_DESCRIPTION = 300


class OptimizeError(RuntimeError):
    """Optimization cannot proceed safely (wrong owner, no evidence, gate failed)."""


def format_for(details: dict) -> str:
    duration = float(details.get("duration_seconds") or 0)
    if 0 < duration <= 180:
        return "shorts"
    return "gameplay" if duration > 1200 else "cuts"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _best_moment(analysis: dict) -> dict:
    moments = (analysis.get("ai_analysis") or {}).get("key_moments") or []
    summary = ""
    if moments:
        first = moments[0]
        summary = str(first.get("description") or first.get("summary") or "").strip()
        if is_detector_text(summary):
            # Texto do detector local não é fato do vídeo; a fala continua como evidência.
            summary = ""
    rows = analysis.get("transcript_segments") or []
    speech = [
        {"text": str(row.get("text", "")).strip()}
        for row in rows
        if str(row.get("text", "")).strip()
    ][:6]
    return {"factual_summary": summary, "transcript_evidence": speech}


def validate_metadata(title: str, description: str, tags: list[str]) -> None:
    if not title.strip() or len(title) > TITLE_LIMIT:
        raise OptimizeError("Título vazio ou acima de 100 caracteres.")
    if is_detector_text(title) or is_detector_text(description):
        raise OptimizeError(
            "Título ou descrição com texto técnico do detector (não é resumo do vídeo)."
        )
    if any(marker in title.casefold() for marker in GENERIC_MARKERS):
        raise OptimizeError("Título genérico: faltou evidência no conteúdo do vídeo.")
    if len(description.encode()) > DESCRIPTION_LIMIT:
        raise OptimizeError("Descrição acima de 5.000 bytes.")
    if _tag_cost(tags) > TAG_LIMIT:
        raise OptimizeError("Tags acima do orçamento de 500 caracteres.")


def prepare_optimization(
    video_id: str,
    *,
    channel_id: str,
    client: Any,
    workdir: Path,
    game: str | None,
    source: Path | None,
    fetch_source: Callable[[str, Path], dict] | None,
    analyze: Callable[[dict, Path, dict], dict],
    research: Callable[[dict], dict],
) -> dict:
    """Return ``{"package_path", "package", "evidence"}``; raises OptimizeError if unsafe."""
    details = asyncio.run(client.get_video_details(video_id))
    if details.get("channel_id") != channel_id:
        raise OptimizeError("O vídeo não pertence ao canal autorizado.")
    if not details.get("title"):
        raise OptimizeError("Não foi possível ler os metadados atuais do vídeo.")
    workdir.mkdir(parents=True, exist_ok=True)

    if source is not None:
        path = source.resolve()
    elif fetch_source is not None:
        path = Path(fetch_source(video_id, workdir)["path"])
    else:
        raise OptimizeError("Sem mídia para analisar: informe --source ou habilite o download.")
    if not path.is_file():
        raise OptimizeError("O arquivo de mídia informado não existe.")
    digest = _sha256(path)
    duration_seconds = float(details.get("duration_seconds") or 0)
    media = {
        "path": str(path),
        "sha256": digest,
        "duration_seconds": duration_seconds,
    }
    context = {"game": game, "enable_whisper": True}
    analysis = analyze(media, workdir, context)
    evidence_moment = _best_moment(analysis)
    if not evidence_moment["factual_summary"] and not evidence_moment["transcript_evidence"]:
        raise OptimizeError(
            "A análise do conteúdo não produziu evidência (momentos ou fala); nada será otimizado."
        )

    market = research({"game": game, "details": details})
    kind = format_for(details)
    title, description, tags = build_media_metadata(
        game=game or "", moment=evidence_moment, research=market, kind=kind
    )
    chapters = None
    if kind != "shorts":
        chapters = write_chapters(
            workdir / "chapters.txt",
            source_sha256=digest,
            media_sha256=digest,
            media_duration=duration_seconds,
            analysis=analysis,
            semantic_events=analysis.get("semantic_events") or [],
        )
        if chapters.get("status") == "READY" and chapters.get("text_path"):
            block = Path(chapters["text_path"]).read_text(encoding="utf-8").strip()
            description = f"{description}\n\nCAPÍTULOS\n{block}"
    description = ensure_links_block(description, limit=DESCRIPTION_LIMIT)
    validate_metadata(title, description, tags)

    package = {
        "channel_id": channel_id,
        "session_id": f"opt-{video_id}",
        "run_id": f"opt-{video_id}",
        "local_date": datetime.now(UTC).astimezone().date().isoformat(),
        "kind": "optimization",
        "candidate_id": video_id,
        "existing_video_id": video_id,
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": details.get("category_id") or "20",
        "report": {
            "status": "READY_FOR_REVIEW",
            "optimizer": "YouTubeMaxOptimizer",
            "format": kind,
            "source_sha256": digest,
            "privacy_before": details.get("privacy_status"),
            "chapters": chapters,
            "evidence": {
                "moment": evidence_moment["factual_summary"],
                "speech_samples": len(evidence_moment["transcript_evidence"]),
            },
            "before": {k: details.get(k) for k in ("title", "description", "tags")},
        },
    }
    package_path = (
        workdir
        / f"package-{hashlib.sha256(json.dumps(package, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]}.json"
    )
    package_path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"package_path": str(package_path), "package": package}


def prepare_title_only(
    video_id: str,
    *,
    channel_id: str,
    client: Any,
    workdir: Path,
    title: str,
) -> dict:
    """`--so-titulo`: package that changes ONLY the title of one owned video.

    No download and no analysis. The evidence is the published description (at least
    300 characters). Description, tags and category stay exactly as they are, so the
    apply step writes the same values back and only the title changes. The cover is
    kept (no thumbnail in the package). Returns ``{"package_path", "package"}``.
    """
    details = asyncio.run(client.get_video_details(video_id))
    if details.get("channel_id") != channel_id:
        raise OptimizeError("O vídeo não pertence ao canal autorizado.")
    if not details.get("title"):
        raise OptimizeError("Não foi possível ler os metadados atuais do vídeo.")
    description = str(details.get("description") or "")
    if len(description.strip()) < TITLE_ONLY_MIN_DESCRIPTION:
        raise OptimizeError(
            "descrição atual curta demais para servir de evidência; use a otimização completa"
        )
    new_title = (title or "").strip()
    if not new_title:
        raise OptimizeError("Informe o título novo com --title.")
    current_title = str(details.get("title") or "").strip()
    if new_title == current_title:
        raise OptimizeError("O título novo é igual ao atual; nada a trocar.")
    tags = list(details.get("tags") or [])

    problems: list[str] = []
    try:
        validate_metadata(new_title, description, tags)
    except OptimizeError as exc:
        problems.append(str(exc))
    problems.extend(check_natural(new_title, "titulo_longo"))
    if problems:
        raise OptimizeError("Título recusado: " + " ".join(problems))

    workdir.mkdir(parents=True, exist_ok=True)
    package = {
        "channel_id": channel_id,
        "session_id": f"opt-{video_id}",
        "run_id": f"opt-{video_id}",
        "local_date": datetime.now(UTC).astimezone().date().isoformat(),
        "kind": "optimization",
        "candidate_id": video_id,
        "existing_video_id": video_id,
        "title": new_title,
        "description": description,
        "tags": tags,
        "category_id": details.get("category_id") or "20",
        "report": {
            "status": "READY_FOR_REVIEW",
            "optimizer": "YouTubeMaxOptimizer",
            "scope": "titulo",
            "format": format_for(details),
            "source_sha256": None,
            "privacy_before": details.get("privacy_status"),
            "chapters": None,
            "evidence": {"source": "descricao_publicada", "description_chars": len(description)},
            "before": {k: details.get(k) for k in ("title", "description", "tags")},
        },
    }
    digest = hashlib.sha256(
        json.dumps(package, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]
    package_path = workdir / f"package-{digest}.json"
    package_path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"package_path": str(package_path), "package": package}


def prepare_links_only(
    video_id: str,
    *,
    channel_id: str,
    client: Any,
    workdir: Path,
) -> dict:
    """`--so-links` (spec 021): package that changes ONLY the description of one owned video.

    Adds the site and Instagram block after the first paragraph. Title, tags and category
    stay exactly as they are, so the apply step writes the same values back. No title
    check runs (the title is not touched) and the cover is kept.
    """
    details = asyncio.run(client.get_video_details(video_id))
    if details.get("channel_id") != channel_id:
        raise OptimizeError("O vídeo não pertence ao canal autorizado.")
    if not details.get("title"):
        raise OptimizeError("Não foi possível ler os metadados atuais do vídeo.")
    current = str(details.get("description") or "")
    if has_links(current):
        raise OptimizeError("A descrição já tem o site e o Instagram; nada a trocar.")
    description = ensure_links_block(current, limit=DESCRIPTION_LIMIT)
    if is_detector_text(description):
        raise OptimizeError("Descrição com texto técnico do detector.")
    if len(description.encode()) > DESCRIPTION_LIMIT:
        raise OptimizeError("Descrição acima de 5.000 bytes.")
    tags = list(details.get("tags") or [])
    workdir.mkdir(parents=True, exist_ok=True)
    package = {
        "channel_id": channel_id,
        "session_id": f"opt-{video_id}",
        "run_id": f"opt-{video_id}",
        "local_date": datetime.now(UTC).astimezone().date().isoformat(),
        "kind": "optimization",
        "candidate_id": video_id,
        "existing_video_id": video_id,
        "title": details.get("title"),
        "description": description,
        "tags": tags,
        "category_id": details.get("category_id") or "20",
        "report": {
            "status": "READY_FOR_REVIEW",
            "optimizer": "YouTubeMaxOptimizer",
            "scope": "links",
            "format": format_for(details),
            "source_sha256": None,
            "privacy_before": details.get("privacy_status"),
            "chapters": None,
            "evidence": {"source": "ordem_do_dono_spec_021", "description_chars": len(description)},
            "before": {k: details.get(k) for k in ("title", "description", "tags")},
        },
    }
    digest = hashlib.sha256(
        json.dumps(package, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]
    package_path = workdir / f"package-{digest}.json"
    package_path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"package_path": str(package_path), "package": package}


def prepare_own_text(
    video_id: str,
    *,
    channel_id: str,
    client: Any,
    workdir: Path,
    text: dict,
) -> dict:
    """`--texto-proprio`: package with the title, description and tags the owner approved.

    ``text`` is ``{"title", "description", "tags"}``, written and reviewed by a person
    (no download, no analysis here). The same validations as a generated package apply
    (title and description limits, tag budget, natural title). Category stays as it is and
    the cover is kept (no thumbnail in the package). The package then goes through the
    usual review and ``aplicar otimização``. Returns ``{"package_path", "package"}``.
    """
    details = asyncio.run(client.get_video_details(video_id))
    if details.get("channel_id") != channel_id:
        raise OptimizeError("O vídeo não pertence ao canal autorizado.")
    if not details.get("title"):
        raise OptimizeError("Não foi possível ler os metadados atuais do vídeo.")
    title = str(text.get("title") or "").strip()
    description = str(text.get("description") or "").strip()
    tags = text.get("tags")
    if not title or not description:
        raise OptimizeError("O texto próprio precisa de title e description.")
    if (
        not isinstance(tags, list)
        or not tags
        or not all(isinstance(tag, str) and tag.strip() for tag in tags)
    ):
        raise OptimizeError("O texto próprio precisa de tags: uma lista de textos.")
    tags = [tag.strip() for tag in tags]
    if len({tag.casefold() for tag in tags}) != len(tags):
        raise OptimizeError("Há tags repetidas no texto próprio.")
    if (
        title == str(details.get("title") or "").strip()
        and description == str(details.get("description") or "").strip()
        and tags == list(details.get("tags") or [])
    ):
        raise OptimizeError("O texto próprio é igual ao atual; nada a trocar.")
    description = ensure_links_block(description, limit=DESCRIPTION_LIMIT)

    problems: list[str] = []
    try:
        validate_metadata(title, description, tags)
    except OptimizeError as exc:
        problems.append(str(exc))
    problems.extend(check_natural(title, "titulo_longo"))
    if problems:
        raise OptimizeError("Texto próprio recusado: " + " ".join(problems))

    workdir.mkdir(parents=True, exist_ok=True)
    package = {
        "channel_id": channel_id,
        "session_id": f"opt-{video_id}",
        "run_id": f"opt-{video_id}",
        "local_date": datetime.now(UTC).astimezone().date().isoformat(),
        "kind": "optimization",
        "candidate_id": video_id,
        "existing_video_id": video_id,
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": details.get("category_id") or "20",
        "report": {
            "status": "READY_FOR_REVIEW",
            "optimizer": "YouTubeMaxOptimizer",
            "scope": "texto_proprio",
            "format": format_for(details),
            "source_sha256": None,
            "privacy_before": details.get("privacy_status"),
            "chapters": None,
            "evidence": {"source": "texto_do_dono", "description_chars": len(description)},
            "before": {k: details.get(k) for k in ("title", "description", "tags")},
        },
    }
    digest = hashlib.sha256(
        json.dumps(package, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]
    package_path = workdir / f"package-{digest}.json"
    package_path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"package_path": str(package_path), "package": package}


def synthetic_state(package: dict) -> dict:
    return {
        "session_id": package["session_id"],
        "run_id": package["run_id"],
        "channel_id": package["channel_id"],
        "date": package["local_date"],
        "created_at": datetime.now(UTC).isoformat(),
    }
