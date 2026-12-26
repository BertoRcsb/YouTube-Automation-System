"""Resumo do `finalizar` (spec 018, T37).

`finish_summary` recebe o `state` da sessão e devolve um dicionário com chaves em português.
Não fala com a rede. A única leitura de disco é o arquivo de capítulos apontado por
`source_chapters.text_path`, para contar as linhas "Fala:"; se o arquivo não existir, o
aviso de capítulos simplesmente não aparece.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.application.services.natural_text import is_detector_text

SOURCE_READY = "DISPONÍVEL"
_CHAPTER_LINE_RE = re.compile(r"^\s*\d{1,2}:\d{2}(?::\d{2})?\s+(.*\S)\s*$")


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _candidate_items(state: dict) -> list[dict[str, Any]]:
    candidates = state.get("candidates")
    values = candidates.values() if isinstance(candidates, dict) else candidates or []
    return [item for item in values if isinstance(item, dict)]


def _duration_seconds(candidate: dict[str, Any]) -> float | None:
    value = _dict(_dict(candidate.get("qc")).get("ffprobe")).get("duration_seconds")
    return float(value) if isinstance(value, (int, float)) else None


def _minutes(seconds: object) -> float | None:
    if isinstance(seconds, (int, float)):
        return round(float(seconds) / 60, 1)
    return None


def _chapter_labels(text_path: object) -> list[str]:
    """Textos das linhas 'MM:SS texto' do arquivo de capítulos; vazio se não der para ler."""
    if not text_path:
        return []
    try:
        lines = Path(str(text_path)).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    labels: list[str] = []
    for line in lines:
        match = _CHAPTER_LINE_RE.match(line)
        if match:
            labels.append(match.group(1))
    return labels


def _short_row(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": candidate.get("candidate_id"),
        "titulo": candidate.get("title"),
        "arquivo": candidate.get("video_path"),
        "duracao_s": _duration_seconds(candidate),
        "origem": candidate.get("moment_source"),
        "texto_do_dono": candidate.get("text_source") == "dono",
        "agendado": bool(candidate.get("order_id")),
    }


def _scheduled_row(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": candidate.get("candidate_id"),
        "tipo": candidate.get("kind"),
        "status": _dict(candidate.get("result")).get("status"),
    }


def finish_summary(state: dict, *, reader_available: bool) -> dict:
    """Monta o resumo da finalização a partir do `state` da sessão."""
    finish = _dict(state.get("finish_result"))
    source = _dict(finish.get("source"))
    chapters = _dict(state.get("source_chapters"))
    items = _candidate_items(state)

    shorts = [_short_row(item) for item in items if item.get("kind") == "shorts"]
    scheduled = [_scheduled_row(item) for item in items if item.get("order_id")]

    labels = _chapter_labels(chapters.get("text_path"))
    fala = sum(1 for label in labels if label.startswith("Fala:"))

    avisos: list[str] = []
    if not shorts:
        if not reader_available:
            avisos.append("o leitor de cenas não está instalado")
        else:
            avisos.append("o leitor não achou combate; escolha trechos com --trecho")
    if any(
        is_detector_text(str(item.get("description") or ""))
        for item in items
        if item.get("kind") == "shorts"
    ):
        avisos.append("descrição com rótulo do detector; use `ajustar texto do short`")
    if labels and fala * 2 > len(labels):
        avisos.append("capítulos fracos (frases de fala); não aplique como estão")
    if finish.get("source_status") != SOURCE_READY:
        avisos.append("a gravação ainda não ficou disponível")

    conferir: list[str] = []
    if any(not row["agendado"] for row in shorts):
        conferir.append("assistir cada Short com áudio antes de publicar")
    conferir.append("conferir no Studio o vídeo da live e a capa")

    return {
        "sessao": state.get("session_id"),
        "live_id": finish.get("live_id") or state.get("live_id"),
        "fonte": {
            "duracao_min": _minutes(source.get("duration_seconds")),
            "altura": source.get("height"),
        },
        "formatos": dict(_dict(state.get("formats"))),
        "shorts": shorts,
        "agendado": scheduled,
        "capitulos": {
            "status": chapters.get("status"),
            "quantidade": chapters.get("count"),
            "arquivo": chapters.get("text_path"),
        },
        "avisos": avisos,
        "conferir": conferir,
    }


def _line(value: object) -> str:
    return "—" if value is None or value == "" else str(value)


def render_markdown(summary: dict) -> str:
    """Texto curto em português com os blocos do resumo."""
    fonte = _dict(summary.get("fonte"))
    capitulos = _dict(summary.get("capitulos"))
    shorts = summary.get("shorts") or []
    scheduled = summary.get("agendado") or []
    lines = [
        f"# Resumo da live {_line(summary.get('live_id'))}",
        "",
        f"Sessão: {_line(summary.get('sessao'))}",
        "",
        "## Fonte",
        f"- Duração: {_line(fonte.get('duracao_min'))} min",
        f"- Altura: {_line(fonte.get('altura'))} px",
        "",
        "## Formatos",
    ]
    formats = _dict(summary.get("formatos"))
    lines += [f"- {name}: {_line(status)}" for name, status in formats.items()] or ["- Nenhum"]
    lines += ["", f"## Shorts ({len(shorts)})"]
    for short in shorts:
        lines.append(
            f"- {_line(short.get('id'))} · {_line(short.get('titulo'))} · "
            f"{_line(short.get('duracao_s'))} s · origem {_line(short.get('origem'))} · "
            f"texto do dono: {'sim' if short.get('texto_do_dono') else 'não'} · "
            f"agendado: {'sim' if short.get('agendado') else 'não'}"
        )
    if not shorts:
        lines.append("- Nenhum")
    lines += ["", "## Agendado"]
    for item in scheduled:
        lines.append(
            f"- {_line(item.get('id'))}: {_line(item.get('tipo'))}, {_line(item.get('status'))}"
        )
    if not scheduled:
        lines.append("- Nada agendado")
    lines += [
        "",
        "## Capítulos",
        f"- Status: {_line(capitulos.get('status'))}",
        f"- Quantidade: {_line(capitulos.get('quantidade'))}",
        f"- Arquivo: {_line(capitulos.get('arquivo'))}",
        "",
        "## Avisos",
    ]
    lines += [f"- {aviso}" for aviso in summary.get("avisos") or []] or ["- Nenhum"]
    lines += ["", "## Conferir"]
    lines += [f"- {item}" for item in summary.get("conferir") or []]
    return "\n".join(lines) + "\n"
