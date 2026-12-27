"""Canonical owner commands for the daily YouTube workflow."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import click
import structlog

from src.application.services.channel_profile import (
    ChannelProfileError,
    expected_channel_id,
    load_channel_profile,
)
from src.application.services.daily_finish_summary import finish_summary, render_markdown
from src.application.services.daily_media_limits import (
    CUT_MAX,
    CUT_MIN,
    GAMEPLAY_MAX,
    GAMEPLAY_MIN,
    OPENING_MAX,
    OPENING_MIN,
    SHORT_MAX,
    SHORT_MIN,
)
from src.application.services.daily_preflight import start_preflight
from src.application.services.daily_session_store import (
    SAO_PAULO,
    VIDEO_ID,
    DailySessionError,
    DailySessionStore,
    read_json,
)
from src.application.services.daily_workflow import DailyWorkflow


def _fold(phrase: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", phrase.casefold())
        if not unicodedata.combining(char)
    )


_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


def extract_video_id(target: str) -> str | None:
    """Return the 11-character video ID from an ID or a YouTube link, else None."""
    from urllib.parse import parse_qs, urlparse

    target = target.strip()
    if VIDEO_ID.fullmatch(target):
        return target
    parsed = urlparse(target if "//" in target else f"https://{target}")
    host = (parsed.hostname or "").casefold()
    if host not in _YOUTUBE_HOSTS:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    candidate = None
    if host == "youtu.be":
        candidate = parts[0] if parts else None
    elif parts and parts[0] in {"shorts", "live", "embed", "v"} and len(parts) > 1:
        candidate = parts[1]
    elif parts == ["watch"]:
        ids = parse_qs(parsed.query).get("v", [])
        candidate = ids[0] if ids else None
    return candidate if candidate and VIDEO_ID.fullmatch(candidate) else None


def _parse_video_ids(raw: str | None) -> list[str] | None:
    """`--videos` (spec 018, T15): ids separados por vírgula, cada um com o formato do YouTube."""
    if raw is None:
        return None
    ids = [part.strip() for part in raw.split(",") if part.strip()]
    if not ids or any(not VIDEO_ID.fullmatch(video_id) for video_id in ids):
        raise DailySessionError(
            "Use --videos com ids de vídeo do YouTube (11 caracteres) separados por vírgula."
        )
    return ids


_SCENARIO = re.compile(r"(?:o\s+)?cen[aá]rio\s+de\s+hoje\s+[eé]:?\s+(.+)", re.IGNORECASE)

SEGMENT_MIN_SECONDS = SHORT_MIN
SEGMENT_MAX_SECONDS = SHORT_MAX


def _timestamp(value: str) -> float:
    parts = value.strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts):
        raise DailySessionError(f"Horário inválido no trecho: {value!r}. Use HH:MM:SS.")
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + float(part)
    return seconds


def parse_segments(values) -> list[dict]:
    """Owner-chosen Short segments (`--trecho HH:MM:SS-HH:MM:SS`), spec 002 RF-06."""
    segments = []
    for raw in values:
        if raw.count("-") != 1:
            raise DailySessionError(f"Trecho inválido: {raw!r}. Use HH:MM:SS-HH:MM:SS.")
        start, end = (_timestamp(part) for part in raw.split("-"))
        length = end - start
        if not SEGMENT_MIN_SECONDS <= length <= SEGMENT_MAX_SECONDS:
            raise DailySessionError(
                f"Trecho {raw!r} precisa ter entre {SEGMENT_MIN_SECONDS:.0f}s e "
                f"{SEGMENT_MAX_SECONDS:.0f}s (Short até 3 minutos)."
            )
        segments.append({"start_s": start, "end_s": end})
    return segments


def parse_cuts(
    values, *, minimum: float = CUT_MIN, maximum: float = CUT_MAX, label: str = "corte"
) -> list[list[dict]]:
    """Owner-chosen montages (`--corte`/`--gameplay A-B[,C-D...]`, spec 003).

    One flag is one video; commas join source intervals into a single montage.
    The edited total must fit the format bounds; the media layer validates the source.
    """
    cuts = []
    for raw in values:
        parts = [item for item in str(raw).split(",") if item.strip()]
        if not parts:
            raise DailySessionError(
                f"Valor inválido em {label}: {raw!r}. Use HH:MM:SS-HH:MM:SS[,...]."
            )
        intervals = []
        for part in parts:
            if part.count("-") != 1:
                raise DailySessionError(f"Trecho inválido no corte: {part!r}.")
            start, end = (_timestamp(value) for value in part.split("-"))
            if not 0 <= start < end:
                raise DailySessionError(f"Trecho {part!r} tem início depois do fim.")
            intervals.append({"start_s": start, "end_s": end})
        ordered = sorted(intervals, key=lambda row: row["start_s"])
        if any(a["end_s"] > b["start_s"] for a, b in zip(ordered, ordered[1:], strict=False)):
            raise DailySessionError(f"Os trechos de {label} {raw!r} se sobrepõem.")
        total = sum(row["end_s"] - row["start_s"] for row in intervals)
        if not minimum <= total <= maximum:
            raise DailySessionError(
                f"{label.capitalize()} {raw!r} soma {total:.0f}s; precisa ficar entre "
                f"{minimum:.0f}s e {maximum:.0f}s."
            )
        cuts.append(intervals)
    return cuts


def parse_opening(value: str | None, montages: list[list[dict]]) -> dict | None:
    """Owner-chosen opening of the gameplay montage (`--abertura A-B`, spec 007 RF-10).

    It leads the montage and may repeat one of its moments, so it is not checked for
    overlap; only its own length and the edited total are bound.
    """
    if not value:
        return None
    if len(montages) != 1:
        raise DailySessionError(
            "Use --abertura somente junto de --gameplay, com uma única gameplay."
        )
    if value.count("-") != 1:
        raise DailySessionError(f"Abertura inválida: {value!r}. Use HH:MM:SS-HH:MM:SS.")
    start, end = (_timestamp(part) for part in value.split("-"))
    length = end - start
    if not OPENING_MIN <= length <= OPENING_MAX:
        raise DailySessionError(
            f"A abertura {value!r} precisa ter de {OPENING_MIN:.0f} a {OPENING_MAX:.0f} s."
        )
    total = length + sum(row["end_s"] - row["start_s"] for row in montages[0])
    if total > GAMEPLAY_MAX:
        raise DailySessionError(
            f"A gameplay com a abertura soma {total:.0f}s; o máximo é {GAMEPLAY_MAX:.0f}s."
        )
    return {"start_s": start, "end_s": end}


def parse_order(phrase: str) -> tuple[str, tuple[str, ...], dict]:
    original = " ".join(phrase.strip().rstrip(".!?").split())
    normalized = _fold(original)
    from src.application.services.live_priority_markers import parse_priority_command

    try:
        if parse_priority_command(phrase):
            return "priority_marker", (), {}
    except ValueError as exc:
        raise DailySessionError(str(exc)) from exc
    live = re.fullmatch(
        r"(?:prepara|prepare|preparar) (?:a )?live(?: de hoje| sobre (.+))?", normalized
    )
    if live:
        game = (
            re.split(r"\s+sobre\s+", original, maxsplit=1, flags=re.IGNORECASE)[-1]
            if live[1]
            else None
        )
        return "prepare", (), {"game": game}
    preparations = {
        "os shorts": "shorts",
        "shorts": "shorts",
        "os cortes": "cuts",
        "cortes": "cuts",
        "as edicoes": "cuts",
        "edicoes": "cuts",
        "a gameplay": "gameplay",
        "as gameplays": "gameplay",
        "gameplay": "gameplay",
        "o video de gameplay": "gameplay",
    }
    if re.fullmatch(r"(?:prepara|prepare|preparar) a gameplay gigante", normalized):
        return "gigante", (), {}
    if media := re.fullmatch(r"(?:prepara|prepare|preparar) (.+)", normalized):
        formats = re.split(r",\s*(?:e\s+)?|\s+e\s+", media[1])
        if all(part in preparations for part in formats):
            return "media", tuple(dict.fromkeys(preparations[part] for part in formats)), {}
    if normalized in {"iniciar", "iniciar a live"}:
        return "start", (), {}
    if normalized in {"finalizar", "finalizar a live"}:
        return "finish", (), {"resumo": True}
    if normalized in {"live ativa", "live iniciada", "a live iniciada"}:
        return "activate", (), {}
    if normalized in {
        "live finalizou",
        "a live finalizou",
        "live finalizada",
        "a live finalizada",
        "finalizei a live",
    }:
        return "finish", (), {}
    for optimize_prefix, optimize_action in (
        (r"(?:otimizar o video|otimizacao maxima do video|otimize o video)", "optimize"),
        (r"preparar otimizacao do video", "optimize_prepare"),
        (r"aplicar otimizacao do video", "optimize_apply"),
    ):
        if optimize := re.fullmatch(optimize_prefix + r" (\S+)", normalized):
            target = original.split(" ")[-1]
            video_id = extract_video_id(target)
            if not video_id or _fold(target) != optimize[1]:
                raise DailySessionError(
                    "Informe o ID (11 caracteres) ou o link do YouTube do vídeo a otimizar."
                )
            return optimize_action, (), {"video_id": video_id}
    if undo := re.fullmatch(r"desfazer capa (\S+)", normalized):
        target = original.split(" ")[-1]
        video_id = extract_video_id(target)
        if not video_id or _fold(target) != undo[1]:
            raise DailySessionError(
                "Informe o ID (11 caracteres) ou o link do YouTube do vídeo cuja capa será desfeita."
            )
        return "cover_undo", (), {"video_id": video_id}
    if re.fullmatch(r"ajustar texto do short(?: .*)?", normalized):
        target = original.split(" ")[-1] if normalized != "ajustar texto do short" else ""
        if not re.fullmatch(r"[0-9a-f]{20}", _fold(target)):
            raise DailySessionError(
                "Informe o ID de 20 caracteres do Short a ajustar: "
                'ajustar texto do short <id> --titulo-short "<gancho>" --descricao "<texto>".'
            )
        return "short_text", (), {"candidate_id": _fold(target)}
    if normalized in {"usar o vidiq para otimizacao maxima", "use o vidiq para otimizacao maxima"}:
        return "vidiq", (), {}
    if normalized in {"status", "status da live"}:
        return "status", (), {}
    if normalized == "anexar thumbnail":
        return "attach", (), {}
    if normalized == "planejar corte no original":
        return "trim", (), {}
    if normalized in {"resetamos o mapa", "tivemos que resetar o mapa"}:
        return "context", (), {"reset": True}
    if normalized == "mudamos de mapa":
        return "context", (), {"map_pending": True}
    if normalized.startswith("mudamos de mapa para "):
        return (
            "context",
            (),
            {"map": original.split(" ", 4)[4], "reset": False, "map_pending": False},
        )
    if normalized == "comecamos outra campanha":
        return "context", (), {"campaign_pending": True}
    if normalized.startswith("comecamos outra campanha sobre "):
        return "context", (), {"campaign": original.split(" ", 4)[4], "campaign_pending": False}
    if scenario := _SCENARIO.fullmatch(original):
        return "context", (), {"scenario": scenario[1].strip()}
    social_orders = {
        "publicar nas redes": "social_publish",
        "listar shorts para redes": "social_inventory",
        "medir redes": "social_metrics",
        "preparar lote nas redes": "social_backfill_prepare",
        "publicar lote nas redes": "social_backfill_publish",
        "cancelar lote nas redes": "social_backfill_cancel",
    }
    if normalized in social_orders:
        return social_orders[normalized], (), {}
    if normalized == "medir o canal":
        return "measure", (), {}
    improvement_orders = {
        "auditar as capas": "cover_audit",
        "preparar capas": "cover_prepare",
        "receber capas": "cover_receive",
        "aplicar capas": "cover_apply",
        "autorizar melhoria continua": "standing_authorize",
        "pausar melhoria continua": "standing_pause",
        "melhorar o canal": "improve",
        "estudar o mercado": "market_study",
        "estudar o vidiq": "vidiq_study",
        "variar texto": "text_variants",
        "medir alcance": "reach_measure",
        "diagnosticar ia": "ai_diagnose",
        "diagnosticar as ias": "ai_diagnose",
    }
    if normalized in improvement_orders:
        return improvement_orders[normalized], (), {}
    if normalized in {"preparar o canal", "prepare o canal", "prepara o canal"}:
        return "channel_prepare", (), {}
    if normalized == "aplicar o canal":
        return "channel_apply", (), {}
    if normalized == "publicar":
        return "publish", (), {}
    raise DailySessionError("Ordem diária não reconhecida. Consulte `daily --help`.")


async def _read_client():
    from src.interfaces.cli.live_commands import _build_youtube_client_async

    return await _build_youtube_client_async()


def _emit(payload: dict) -> None:
    if payload.get("status") == "THUMBNAIL_PROMPTS":
        # The variants stay in the session files; the prompt to paste is the epic
        # cover prompt, shown once by `_show_cover_prompt` (spec 016).
        return
    if payload.get("research_status") == "INCOMPLETA":
        reason = payload.get("research_error") or "motivo não registrado"
        click.echo(
            f"⚠ PESQUISA INCOMPLETA: {reason}\n"
            "  O pacote saiu sem referências suficientes; rode `preparar a live` de novo "
            "antes de `live ativa`.",
            err=True,
        )
    for warning in payload.get("avisos") or []:
        click.echo(f"⚠ {warning}", err=True)
    if payload.get("session_id"):
        payload = {"run_id": payload["session_id"], **payload}
    click.echo(json.dumps(payload, indent=2, ensure_ascii=False))


def _utc_schedule(value: str | None, privacy: str | None) -> str | None:
    if not value:
        return None
    if privacy not in {None, "public"}:
        raise DailySessionError("O agendamento requer visibilidade final pública.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DailySessionError(
            "Use data e hora ISO em --publish-at, como 2026-12-01T21:00."
        ) from exc
    if "T" not in value and " " not in value:
        raise DailySessionError("Informe data e hora em --publish-at.")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=SAO_PAULO)
    if parsed <= datetime.now(UTC):
        raise DailySessionError("O horário de publicação precisa ser futuro.")
    return parsed.astimezone(UTC).isoformat()


@click.command("daily")
@click.argument("order")
@click.option("--session-id", help="Sessão quando houver mais de uma elegível.")
@click.option("--platform", help="Plataforma confirmada da live.")
@click.option("--game", help="Jogo do vídeo em `otimizar o vídeo` (padrão: detectado pelo título).")
@click.option("--map", "map_name", help="Mapa confirmado da live.")
@click.option("--campaign", help="Campanha confirmada da live.")
@click.option("--mode", type=click.Choice(["PvE", "PvP", "PvPvE"], case_sensitive=False))
@click.option(
    "--detail", multiple=True, help="Fato confirmado para a descrição. Pode ser repetido."
)
@click.option("--server", help="Servidor confirmado da live.")
@click.option("--hook", help="Objetivo ou contexto confirmado da transmissão.")
@click.option(
    "--title",
    "live_title",
    help="Título exato da live, escolhido pelo dono (vale no lugar do título gerado).",
)
@click.option("--cenario", "scenario", help="Cenário confirmado da live (vira fato na descrição).")
@click.option(
    "--primeira-linha",
    "primeira_linha",
    help="Primeira frase da descrição da live, exata (vale no lugar da frase padrão).",
)
@click.option(
    "--trecho",
    "segments",
    multiple=True,
    help="Trecho para Short em `live finalizada`/`preparar os shorts`: HH:MM:SS-HH:MM:SS.",
)
@click.option(
    "--titulo-short",
    "short_title",
    help="Título (gancho) do Short de um `--trecho` do dono, ou de `ajustar texto do short <id>`; sem as hashtags do nicho.",
)
@click.option(
    "--corte",
    "cuts_spec",
    multiple=True,
    help="Corte escolhido em `preparar os cortes`: HH:MM:SS-HH:MM:SS[,...]; um flag por corte.",
)
@click.option(
    "--gameplay",
    "gameplay_spec",
    multiple=True,
    help=(
        "Gameplay escolhida em `preparar a gameplay`: HH:MM:SS-HH:MM:SS[,...] "
        f"({GAMEPLAY_MIN / 60:.0f} a {GAMEPLAY_MAX / 60:.0f} min)."
    ),
)
@click.option(
    "--abertura",
    "opening_spec",
    help="Abertura da `--gameplay`: HH:MM:SS-HH:MM:SS (8 a 15 s); pode repetir um momento dela.",
)
@click.option(
    "--reabrir",
    "reopen",
    is_flag=True,
    help="Em `preparar os ...`, reabre uma sessão publicada ou limpa para novos derivados.",
)
@click.option(
    "--partes",
    help="Em `preparar a gameplay gigante`: sessões de origem separadas por vírgula, na ordem das partes.",
)
@click.option(
    "--alvo-min",
    "target_min",
    type=int,
    help="Em `preparar a gameplay gigante`: 20–75 min (padrão 60); Berto semanal: 15–25 min.",
)
@click.option(
    "--weekly-mode",
    type=click.Choice(["single", "split"]),
    help="Canal Berto: compilação semanal fechada única ou dividida, conforme revisão.",
)
@click.option(
    "--minimum-reviewed-seconds",
    type=click.IntRange(60, 900),
    help="Canal Berto: minimo editorial revisado, sem preencher com cenas fracas.",
)
@click.option(
    "--quality-minimum-reason",
    help="Justificativa editorial obrigatoria se o minimo for menor que 900 segundos.",
)
@click.option(
    "--foco",
    "foco",
    type=click.Choice(["intensidade", "combate"]),
    default="intensidade",
    show_default=True,
    help="Em `preparar a gameplay gigante`: `combate` prioriza tiros e explosões (áudio impulsivo).",
)
@click.option(
    "--agora",
    "now_flag",
    is_flag=True,
    help="Em `publicar lote nas redes`: todos os Reels vencem na próxima passada do agendador.",
)
@click.option(
    "--republicar",
    "republish",
    is_flag=True,
    help="Em `publicar lote nas redes`: arquiva os registros anteriores dos mesmos Shorts e publica de novo.",
)
@click.option(
    "--quantidade",
    "quantity",
    type=click.IntRange(min=1, max=50),
    help="Em `preparar lote nas redes`: quantos Shorts baixar (padrão: social_backfill.max_items).",
)
@click.option(
    "--videos",
    "videos",
    help="Em `preparar capas`: ids dos vídeos separados por vírgula; prepara só eles, mesmo no padrão.",
)
@click.option(
    "--estilo",
    "estilo",
    type=click.Choice(["estudo_018"]),
    help="Em `preparar capas`: estilo da capa (estudo_018 = teste do estilo do estudo).",
)
@click.option("--reset-map", is_flag=True, help="Registra reset confirmado do mapa.")
@click.option("--live-id", help="ID da live de origem ao encerrar, se necessário.")
@click.option("--video-id", help="Vídeo de destino para a proposta de corte no original.")
@click.option(
    "--trim-start", type=click.FloatRange(min=0), help="Início do trecho a remover, em segundos."
)
@click.option(
    "--trim-end", type=click.FloatRange(min=0), help="Fim do trecho a remover, em segundos."
)
@click.option(
    "--reference", type=click.Path(exists=True, dir_okay=False, path_type=Path), multiple=True
)
@click.option(
    "--source", type=click.Path(exists=True, dir_okay=False, path_type=Path), multiple=True
)
@click.option("--thumbnail", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--art-attestation", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--confirm-art",
    is_flag=True,
    help="Confirma a qualidade, os logos oficiais e a assinatura da arte que está anexando.",
)
@click.option("--kind", type=click.Choice(["live", "shorts", "cuts", "gameplay"]), default="live")
@click.option("--candidate-id", help="Candidato exato para anexar arte ou publicar.")
@click.option("--privacy", type=click.Choice(["public", "unlisted", "private"]))
@click.option("--publish-at", help="Data e hora ISO. Horários locais usam America/Sao_Paulo.")
@click.option("--social-review", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--no-publish",
    is_flag=True,
    help="Em `live finalizada`, para em READY_FOR_REVIEW sem escrever no YouTube.",
)
@click.option(
    "--so-encerrar",
    is_flag=True,
    help="Em `live finalizada`, apenas encerra a sessão (sem VOD, derivados ou publicação).",
)
@click.option(
    "--so-checar",
    "so_checar",
    is_flag=True,
    help="Em `iniciar`, só roda a conferência prévia e relata; não ativa a live nem escreve no YouTube.",
)
@click.option(
    "--sombra",
    "shadow",
    is_flag=True,
    help="Em `melhorar o canal`, só prepara e relata, sem escrever no canal.",
)
@click.option(
    "--confirmo-limites",
    "confirm_limits",
    is_flag=True,
    help="Em `autorizar melhoria contínua`, confirma os limites mostrados (sem terminal interativo).",
)
@click.option(
    "--evento",
    type=click.Choice(["COMBAT", "EXPLOSION", "RESCUE", "ADVANCE", "DEATH", "HUMOR"]),
    help="Em `variar texto`: evento do trecho (obrigatório).",
)
@click.option(
    "--descricao",
    help="Em `variar texto`: o que o trecho mostra (obrigatório). Use --cenario para o cenário. Em `ajustar texto do short <id>`: a descrição do Short.",
)
@click.option(
    "--tipo",
    "tipo_texto",
    type=click.Choice(["titulo_short", "capa", "legenda_reel", "titulo_longo"]),
    help="Em `variar texto`: titulo_short (padrão), capa (letreiro), legenda_reel ou titulo_longo (vídeo longo).",
)
@click.option(
    "--so-titulo",
    "so_titulo",
    is_flag=True,
    help="Em `preparar otimização do vídeo`: troca só o título (exige --title). Não baixa nem analisa o vídeo.",
)
@click.option(
    "--so-links",
    "so_links",
    is_flag=True,
    help="Em `preparar otimização do vídeo`: põe só o site e o Instagram na descrição (spec 021). Título, tags e capa ficam como estão.",
)
@click.option(
    "--texto-proprio",
    "texto_proprio",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help=(
        "Em `preparar otimização do vídeo`: arquivo JSON com title, description e tags escritos e "
        "revisados por uma pessoa. Não baixa nem analisa o vídeo; a capa atual é mantida."
    ),
)
@click.option(
    "--studio-receipt",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Em status da live com sessão explícita: registrar readback assistido local, sem executar Studio.",
)
@click.option("--wait-seconds", default=120, type=click.IntRange(0, 900), show_default=True)
def daily(
    order,
    session_id,
    platform,
    game,
    map_name,
    campaign,
    mode,
    detail,
    server,
    hook,
    live_title,
    scenario,
    primeira_linha,
    segments,
    short_title,
    cuts_spec,
    gameplay_spec,
    opening_spec,
    reopen,
    foco,
    partes,
    target_min,
    weekly_mode,
    minimum_reviewed_seconds,
    quality_minimum_reason,
    now_flag,
    republish,
    quantity,
    reset_map,
    live_id,
    video_id,
    trim_start,
    trim_end,
    reference,
    source,
    thumbnail,
    art_attestation,
    confirm_art,
    kind,
    candidate_id,
    privacy,
    publish_at,
    wait_seconds,
    social_review,
    no_publish,
    so_encerrar,
    shadow,
    confirm_limits,
    videos,
    estilo,
    evento,
    descricao,
    tipo_texto,
    so_titulo,
    so_links,
    texto_proprio,
    so_checar,
    studio_receipt,
):
    """Execute uma ordem do proprietário, como `daily 'preparar a live'`.

    Ordens: preparar live de hoje [ou preparar a live sobre <jogo>], o cenário de hoje é <texto>, live ativa, live finalizada (encadeia VOD, derivados e publicação agendada),
    ultimos N minutos bons para short/corte/gameplay (marca prioridade),
    preparar os shorts, preparar os cortes, preparar a gameplay,
    preparar a gameplay gigante --partes <sessão>,<sessão>, publicar,
    publicar nas redes, preparar lote nas redes [--quantidade N] (baixa os melhores Shorts, só local),
    publicar lote nas redes --social-review <arquivo> (agenda Reels no Instagram), usar o vidIQ para otimização máxima, anexar thumbnail,
    medir o canal (só leitura no canal), preparar o canal (local: palavras-chave,
    descrição e idioma do canal), aplicar o canal (escrita, exige o pacote preparado),
    auditar as capas (só leitura), preparar capas [--quantidade N] (local), aplicar capas (escrita),
    melhorar o canal [--sombra], autorizar melhoria contínua, pausar melhoria contínua (spec 017) e status.
    """
    occurred_at = datetime.now(UTC)
    from src.interfaces.cli import live_priority_commands as priority

    if not structlog.is_configured():
        structlog.configure(logger_factory=lambda *_: structlog.PrintLogger(file=sys.stderr))
    storage = Path(os.getenv("STORAGE_PATH", "storage")).resolve()
    try:
        channel = expected_channel_id()
    except ChannelProfileError as exc:
        raise click.ClickException(str(exc)) from exc
    store = DailySessionStore(storage / "live_sessions", channel)
    workflow = DailyWorkflow(store, _read_client, _emit)
    try:
        action, formats, updates = parse_order(order)
        if studio_receipt and (action != "status" or not session_id):
            raise DailySessionError(
                "Use --studio-receipt somente com status da live e --session-id explícito."
            )
        if so_checar and action != "start":
            raise DailySessionError("Use --so-checar somente com `iniciar`.")
        if social_review and action not in {
            "social_publish",
            "social_metrics",
            "social_backfill_publish",
        }:
            raise DailySessionError(
                "Use --social-review com `publicar nas redes`, `publicar lote nas redes` "
                "ou `medir redes`."
            )
        if (now_flag or republish) and action != "social_backfill_publish":
            raise DailySessionError("Use --agora e --republicar com `publicar lote nas redes`.")
        if quantity is not None and action not in {"social_backfill_prepare", "cover_prepare"}:
            raise DailySessionError(
                "Use --quantidade somente com `preparar lote nas redes` ou `preparar capas`."
            )
        video_ids = _parse_video_ids(videos)
        if (video_ids is not None or estilo) and action != "cover_prepare":
            raise DailySessionError("Use --videos e --estilo somente com `preparar capas`.")
        if shadow and action != "improve":
            raise DailySessionError("Use --sombra somente com `melhorar o canal`.")
        if confirm_limits and action != "standing_authorize":
            raise DailySessionError(
                "Use --confirmo-limites somente com `autorizar melhoria contínua`."
            )
        if (evento or tipo_texto) and action not in {"text_variants", "short_text"}:
            raise DailySessionError(
                "Use --evento, --descricao e --tipo somente com `variar texto`."
            )
        if descricao and action not in {"text_variants", "short_text"}:
            raise DailySessionError(
                "Use --evento, --descricao e --tipo somente com `variar texto`."
            )
        if (evento or tipo_texto) and action == "short_text":
            raise DailySessionError(
                "Use somente --titulo-short e --descricao com `ajustar texto do short`."
            )
        if action == "short_text" and not (short_title and descricao):
            raise DailySessionError(
                "Informe --titulo-short e --descricao em `ajustar texto do short <id>`."
            )
        if so_titulo and action != "optimize_prepare":
            raise DailySessionError("Use --so-titulo somente com `preparar otimização do vídeo`.")
        if so_links and (action != "optimize_prepare" or so_titulo or texto_proprio or live_title):
            raise DailySessionError(
                "Use --so-links só com `preparar otimização do vídeo`, sem --so-titulo, --title nem --texto-proprio."
            )
        if texto_proprio and action != "optimize_prepare":
            raise DailySessionError(
                "Use --texto-proprio somente com `preparar otimização do vídeo`."
            )
        if texto_proprio and (so_titulo or live_title):
            raise DailySessionError(
                "--texto-proprio já traz o título: não combine com --so-titulo nem --title."
            )
        if action in {
            "social_publish",
            "social_inventory",
            "social_metrics",
            "social_backfill_prepare",
            "social_backfill_publish",
            "social_backfill_cancel",
        }:
            from src.interfaces.cli.social_commands import execute_social

            _emit(
                asyncio.run(
                    execute_social(
                        action,
                        store,
                        _read_client,
                        social_review,
                        quantity,
                        {"immediate": now_flag, "republish": republish},
                    )
                )
            )
            return
        if (live_id and action not in {"finish", "activate", "start", "priority_marker"}) or (
            video_id and action != "trim"
        ):
            raise DailySessionError(
                "Use --live-id para iniciar, marcar ou encerrar a live e --video-id na proposta de corte."
            )
        if so_encerrar and action != "finish":
            raise DailySessionError("Use --so-encerrar somente com `live finalizada`.")
        if no_publish and action != "finish":
            raise DailySessionError("Use --no-publish somente com `live finalizada`.")
        if segments and not (action == "finish" or (action == "media" and "shorts" in formats)):
            raise DailySessionError("Use --trecho com `live finalizada` ou `preparar os shorts`.")
        if short_title and not segments and not gameplay_spec and action != "short_text":
            raise DailySessionError("Use --titulo-short junto com --trecho ou --gameplay.")
        if reopen and action not in {"media", "gigante"}:
            raise DailySessionError(
                "Use --reabrir somente com `preparar os shorts/cortes/gameplay`."
            )
        if (
            minimum_reviewed_seconds is not None or quality_minimum_reason is not None
        ) and action != "gigante":
            raise DailySessionError(
                "Use o minimo revisado somente com `preparar a gameplay gigante`."
            )
        if weekly_mode is not None and action != "gigante":
            raise DailySessionError("Use --weekly-mode somente com `preparar a gameplay gigante`.")
        if (partes or target_min is not None) and action != "gigante":
            raise DailySessionError(
                "Use --partes e --alvo-min somente com `preparar a gameplay gigante`."
            )
        if action == "gigante" and (not partes or session_id):
            raise DailySessionError(
                "Informe as sessões de origem em --partes (separadas por vírgula); "
                "--session-id não vale nesta ordem."
            )
        if cuts_spec and not (action == "media" and "cuts" in formats):
            raise DailySessionError("Use --corte somente com `preparar os cortes`.")
        owner_segments = parse_segments(segments)
        from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

        if channel == BERTO_EDITORIAL_CHANNEL_ID and len(owner_segments) > 1:
            raise DailySessionError("Informe somente um trecho do dono para o Short diario.")
        owner_cuts = parse_cuts(cuts_spec)
        if gameplay_spec and not (action == "media" and "gameplay" in formats):
            raise DailySessionError("Use --gameplay somente com `preparar a gameplay`.")
        owner_gameplay = parse_cuts(
            gameplay_spec, minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay"
        )
        owner_opening = parse_opening(opening_spec, owner_gameplay)
        if (privacy or publish_at) and action != "publish":
            raise DailySessionError("Use --privacy e --publish-at com `publicar`.")
        if candidate_id and action not in {"attach", "publish"}:
            raise DailySessionError("Use --candidate-id ao anexar arte ou publicar um candidato.")
        if action == "publish" and kind != "live":
            if formats and kind not in formats:
                raise DailySessionError("O formato da ordem difere de --kind.")
            formats = (kind,)
        if confirm_art and (
            action not in {"prepare", "attach"} or not thumbnail or art_attestation
        ):
            raise DailySessionError(
                "Use --confirm-art ao anexar a imagem, ou forneça --art-attestation."
            )
        if action in {"prepare", "context"}:
            updates.update(
                {
                    "platform": platform,
                    "map": map_name or updates.get("map"),
                    "campaign": campaign or updates.get("campaign"),
                    "mode": mode,
                    "description_details": list(detail) if detail else None,
                    "server": server,
                    "hook": hook,
                    "title": live_title,
                    "scenario": scenario or updates.get("scenario"),
                    "primeira_linha": primeira_linha or updates.get("primeira_linha"),
                    "reset": True if reset_map else updates.get("reset"),
                }
            )
        if action == "optimize":
            result = _optimize(store, channel, updates["video_id"], game, source, wait_seconds)
            _emit(result)
            return
        if action == "optimize_prepare":
            result = _optimize_prepare(
                store,
                channel,
                updates["video_id"],
                game,
                source,
                wait_seconds,
                so_titulo=so_titulo,
                title=live_title,
                texto_proprio=texto_proprio,
                so_links=so_links,
            )
            _emit(result)
            return
        if action == "optimize_apply":
            _emit(_optimize_apply(store, channel, updates["video_id"]))
            return
        if action == "measure":
            _emit(_measure(storage, channel))
            return
        if action in {
            "cover_audit",
            "cover_prepare",
            "cover_receive",
            "cover_apply",
            "standing_authorize",
            "standing_pause",
            "improve",
            "market_study",
            "vidiq_study",
            "text_variants",
            "cover_undo",
            "reach_measure",
            "ai_diagnose",
        }:
            from src.application.services.daily_publication import DailyPublication
            from src.interfaces.cli import improvement_commands

            _emit(
                improvement_commands.run(
                    action,
                    store=store,
                    storage=storage,
                    channel=channel,
                    quantity=quantity,
                    shadow=shadow,
                    confirm_limits=confirm_limits,
                    read_client=_read_client,
                    publication=lambda: _publication(DailyPublication, store),
                    video_id=updates.get("video_id"),
                    video_ids=video_ids,
                    style=estilo or None,
                    evento=evento,
                    descricao=descricao,
                    tipo_texto=tipo_texto,
                    cenario=scenario,
                )
            )
            return
        if action in {"channel_prepare", "channel_apply"}:
            _emit(_channel(action, storage, channel))
            return
        if action == "trim":
            from src.application.services.daily_studio import plan_daily_studio

            if (
                not VIDEO_ID.fullmatch(video_id or "")
                or trim_start is None
                or trim_end is None
                or not 0 <= trim_start < trim_end
                or trim_end == float("inf")
            ):
                raise DailySessionError(
                    "Informe --video-id, --trim-start e --trim-end válidos para gerar a proposta."
                )
            operations = plan_daily_studio(
                kind="video",
                live_id=None,
                required=["trim"],
                artifacts={
                    "trim_start_seconds": trim_start,
                    "trim_end_seconds": trim_end,
                },
            )
            proposal = next(item for item in operations if item["operation"] == "trim")
            proposal["target"] = {"channel_id": channel, "video_id": video_id}
            offsets = proposal["payload"]
            result = {
                "status": "PROPOSTA_LOCAL",
                "preview_url": f"https://studio.youtube.com/video/{video_id}/editor",
                "operation": proposal,
                "confirmation_after_preview": (
                    f"CONFIRM_TRIM {video_id} {offsets['start_timecode']} {offsets['end_timecode']}"
                ),
            }
        elif action == "gigante":
            result = _gigante(
                store,
                partes,
                target_min,
                reopen,
                foco,
                weekly_mode=weekly_mode,
                minimum_reviewed_seconds=minimum_reviewed_seconds,
                quality_minimum_reason=quality_minimum_reason,
            )
        elif action == "prepare":
            result = workflow.prepare(
                session_id, context=updates, references=reference, sources=source
            )
            result["priority_clock"] = priority.arm(store, result["session_id"])
            cover = load_channel_profile()
            if (
                not thumbnail
                and not art_attestation
                and cover.thumbnail_mode == "fixa"
                and cover.thumbnail_fixed
            ):
                # The creator's fixed cover, approved in `configurar` and bound to its hash.
                from src.interfaces.cli.setup_commands import fixed_cover_attestation

                thumbnail = Path(cover.thumbnail_fixed)
                art_attestation = fixed_cover_attestation(thumbnail)
                if not art_attestation.is_file():
                    raise DailySessionError(
                        "A capa fixa não tem aprovação registrada. Rode: configurar perfil "
                        "--thumbnail fixa --imagem <arquivo>"
                    )
            if not thumbnail and os.getenv("DAILY_ART_AI", "1") != "0":
                result["art_auto"] = _auto_art(
                    workflow,
                    store,
                    result["session_id"],
                    mode=cover.thumbnail_mode,
                    own_image=cover.thumbnail_own_image or None,
                )
                _show_cover_prompt(result["art_auto"], store.directory(result["session_id"]))
                if package := store.load(result["session_id"]).get("live_package"):
                    result["package"] = package
            if thumbnail:
                thumbnail = _fit_cover(
                    thumbnail, store.directory(result["session_id"]), "live", art_attestation
                )
                art = workflow.attach_art(
                    result["session_id"],
                    path=thumbnail,
                    kind="live",
                    candidate_id=None,
                    attestation=read_json(art_attestation) if art_attestation else None,
                    owner_confirmed=confirm_art,
                )
                result["art"] = art["art"]
                if package := store.load(result["session_id"]).get("live_package"):
                    result["package"] = package
            # Art attachment may rebuild the exact package; return its actual
            # review status instead of the stale pre-attachment preview.
            if package := result.get("package"):
                from src.application.services.daily_workflow import live_package_preview

                result.update(live_package_preview(Path(package)))
                result["studio_handoff"] = workflow.live_studio_status(result["session_id"])
        elif (
            action == "context"
            and not session_id
            and all(state.get("ended_at") for state in store.all())
        ):
            result = store.set_next_context(updates)
        else:
            selected = store.select(
                session_id,
                purpose="context"
                if action in {"attach", "vidiq"}
                and not session_id
                and any(not state.get("ended_at") for state in store.all())
                and kind == "live"
                else ("activate" if action in {"start", "priority_marker"} else action),
            )
            if owner_segments:
                workflow.set_owner_segments(selected, owner_segments)
                workflow.set_owner_short_title(selected, short_title or "")
            if owner_cuts:
                workflow.set_owner_cuts(selected, owner_cuts)
            if owner_gameplay:
                if short_title:
                    workflow.set_owner_short_title(selected, short_title)
                workflow.set_owner_cuts(selected, owner_gameplay, key="owner_gameplay")
                # A new montage never inherits the opening chosen for an earlier one.
                workflow.set_owner_cuts(
                    selected,
                    [[owner_opening]] if owner_opening else [],
                    key="owner_gameplay_opening",
                )
            if action == "status":
                handoff = workflow.live_studio_status(
                    selected, receipt=read_json(studio_receipt) if studio_receipt else None
                )
                result = {
                    **store.load(selected),
                    "priority_clock": priority.snapshot(store, selected),
                    "studio_handoff": handoff,
                }
            elif action == "priority_marker":
                result = priority.mark(store, selected, order, occurred_at, live_id)
            elif action == "start" and so_checar:
                result = {
                    "status": "CONFERENCIA",
                    "session_id": selected,
                    "preflight": _start_check(store, selected, storage),
                }
            elif action == "context":
                result = workflow.update_context(selected, context=updates)
            elif action == "attach":
                if thumbnail is None:
                    raise DailySessionError("Informe o arquivo em --thumbnail.")
                thumbnail = _fit_cover(thumbnail, store.directory(selected), kind, art_attestation)
                result = workflow.attach_art(
                    selected,
                    path=thumbnail,
                    kind=kind,
                    candidate_id=candidate_id,
                    attestation=read_json(art_attestation) if art_attestation else None,
                    owner_confirmed=confirm_art,
                )
            elif action == "vidiq":
                result = workflow.enrich(selected)
            elif action == "short_text":
                result = workflow.set_candidate_text(
                    selected,
                    updates["candidate_id"],
                    title_hook=short_title or "",
                    description=descricao or "",
                )
            elif action == "finish" and so_encerrar:
                clock = asyncio.run(priority.close(store, selected, _read_client, live_id))
                result = workflow.finish(selected, sources=source, live_id=live_id)
                result["priority_clock"] = clock
            elif action == "finish":
                from src.application.graphs.daily_graph import run_post_live
                from src.application.services.daily_publication import DailyPublication

                clock = asyncio.run(priority.close(store, selected, _read_client, live_id))
                result = run_post_live(
                    workflow,
                    session_id=selected,
                    live_id=live_id,
                    sources=source,
                    no_publish=no_publish,
                    wait_seconds=wait_seconds,
                    publication_factory=lambda: _publication(DailyPublication, store),
                )
                result["priority_clock"] = clock
            elif action == "media":
                from src.application.services.daily_short_capacity import (
                    BERTO_EDITORIAL_CHANNEL_ID,
                    prepare_one_daily_short,
                )

                if channel == BERTO_EDITORIAL_CHANNEL_ID and "shorts" in formats:
                    if tuple(formats) != ("shorts",):
                        raise DailySessionError("Prepare somente um Short diario nesta ordem.")
                    result = prepare_one_daily_short(
                        workflow, selected, sources=source, reopen=reopen
                    )
                else:
                    result = workflow.prepare_media(
                        selected, kinds=formats, sources=source, required_studio=(), reopen=reopen
                    )
            else:
                from src.application.services.daily_publication import DailyPublication

                preflight = None
                if action == "start":
                    preflight = _start_check(store, selected, storage)
                    if preflight["status"] == "BLOQUEADO":
                        _emit(
                            {
                                "status": "NAO_INICIADA",
                                "session_id": selected,
                                "preflight": preflight,
                            }
                        )
                        blocks = [
                            item["detalhe"]
                            for item in preflight["checks"]
                            if item["status"] == "BLOQUEIO"
                        ]
                        raise click.ClickException("Live não iniciada: " + " ".join(blocks))
                clock = None
                if action in {"activate", "start"}:
                    clock = asyncio.run(priority.bind_start(store, selected, _read_client, live_id))
                    if not clock.get("clock_confirmed"):
                        _emit({**clock, "priority_clock": clock})
                        return
                if action == "publish":
                    from src.application.services.daily_workflow import (
                        require_daily_publication_allowed,
                    )

                    require_daily_publication_allowed(channel)
                publication = _publication(DailyPublication, store)
                if action in {"activate", "start"}:
                    result = workflow.activate(
                        selected, publication=publication, wait_seconds=wait_seconds
                    )
                    result = {**result, "priority_clock": clock}
                    if preflight is not None:
                        result = {**result, "preflight": preflight}
                elif privacy is None and publish_at is None:
                    from src.application.graphs.daily_graph import publish_in_slots

                    scheduled = publish_in_slots(
                        workflow,
                        selected,
                        publication,
                        kinds=formats,
                        wait_seconds=wait_seconds,
                        candidate_id=candidate_id,
                    )
                    result = {**scheduled["publish"], "slots": scheduled["slots"]}
                else:
                    result = workflow.publish(
                        selected,
                        publication=publication,
                        kinds=formats,
                        privacy=privacy,
                        publish_at=_utc_schedule(publish_at, privacy),
                        required_studio=(),
                        wait_seconds=wait_seconds,
                        candidate_id=candidate_id,
                    )
        if action in {"prepare", "attach"} and result.get("session_id") and kind == "live":
            result["studio_handoff"] = workflow.live_studio_status(result["session_id"])
        if action == "media":
            result["priority_clock"] = priority.snapshot(store, selected)
        if result.get("session_id") and action != "status":
            current = store.load(result["session_id"])
            result = {**result, "phase": current["phase"], "state": current["status"]}
        if action == "finish" and updates.get("resumo") and not so_encerrar:
            result = _attach_finish_summary(store, selected, result)
        _emit(result)
    except (ValueError, RuntimeError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc


def _reader_available() -> bool:
    """Mesma checagem do leitor de cenas que a conferência do `iniciar` usa."""
    from src.application.services.daily_preflight import _default_reader_available

    return _default_reader_available()


def _start_check(store: DailySessionStore, session_id: str, storage: Path) -> dict:
    """Conferência prévia do `iniciar` (spec 018, T34): lê o estado e não escreve nada."""
    return start_preflight(
        store.load(session_id), today=datetime.now(SAO_PAULO).date(), storage=storage
    )


def _attach_finish_summary(store: DailySessionStore, session_id: str, result: dict) -> dict:
    """Resumo do `finalizar` (spec 018, T37). Uma falha aqui nunca derruba a finalização."""
    try:
        summary = finish_summary(store.load(session_id), reader_available=_reader_available())
        (store.directory(session_id) / "resumo.md").write_text(
            render_markdown(summary), encoding="utf-8"
        )
    except Exception as exc:
        return {**result, "resumo_erro": f"{type(exc).__name__}: {exc}"}
    return {**result, "resumo": summary}


class _UnavailableClient:
    """Stands in for a YouTube client that could not be built: its first read says why."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def get_authenticated_channel(self):
        raise self._error


def _channel(action: str, storage: Path, channel: str) -> dict:
    """`preparar o canal` (read-only) and `aplicar o canal` (gateway write with readback)."""
    from src.application.services.daily_channel import DailyChannel

    service = DailyChannel(
        storage=storage,
        channel_id=channel,
        client_factory=lambda: asyncio.run(_read_client()),
    )
    if action == "channel_apply":
        return service.apply()
    result = service.prepare()
    if result["status"] == "READY_FOR_REVIEW":
        checks = result["checks"]
        click.echo(
            f"Palavras-chave: {checks['keywords_chars']}/{checks['keywords_limit']} caracteres · "
            f"descrição: {checks['description_chars']}/{checks['description_limit']} caracteres. "
            "Revise antes e depois; para escrever, ordene `aplicar o canal`.",
            err=True,
        )
    return result


def _measure(storage: Path, channel: str) -> dict:
    """`medir o canal`: reads the channel and Analytics; writes only the local learning ledgers.

    Never runs inside another order. An unavailable login or Analytics becomes a
    partial status with the scoreboard of what is already recorded, never an error.
    """
    from src.application.services.learning.age_metrics import measure_channel

    async def run() -> dict:
        analytics = None
        try:
            client = await _read_client()
        except Exception as exc:  # e.g. an expired login: reported as a failed channel read
            client = _UnavailableClient(exc)
        else:
            try:
                from src.infrastructure.youtube.youtube_analytics_client import (
                    YouTubeAnalyticsClient,
                )

                analytics = YouTubeAnalyticsClient(client.credentials)
            except Exception:  # reported by the service as a partial measurement
                pass
        return await measure_channel(
            client, analytics, channel_id=channel, base_dir=storage / "learning"
        )

    return asyncio.run(run())


def _gigante(
    store: DailySessionStore,
    partes: str,
    target_min: int | None,
    reopen: bool,
    focus: str = "intensidade",
    *,
    weekly_mode: str | None = None,
    minimum_reviewed_seconds: int | None = None,
    quality_minimum_reason: str | None = None,
) -> dict:
    """`preparar a gameplay gigante`: local compilation of every part; no remote write.

    The only remote calls are read-only (own-channel check before downloading a part's
    VOD). A part whose VOD is not ready is reported and does not block the others.
    """
    from src.application.services.daily_gameplay_gigante import (
        prepare_gameplay_gigante,
        validate_target_minutes,
    )
    from src.application.services.daily_vod import fetch_own_vod

    ids = [item.strip() for item in partes.split(",") if item.strip()]
    from src.application.services.weekly_compilation_runtime import BERTO_CHANNEL

    if store.channel_id == BERTO_CHANNEL:
        if target_min is not None and not 15 <= target_min <= 25:
            raise DailySessionError(
                "No compilado semanal, --alvo-min deve ficar entre 15 e 25 minutos."
            )
        return prepare_gameplay_gigante(
            store,
            ids,
            target_minutes=target_min,
            reopen=reopen,
            focus=focus,
            weekly_mode=weekly_mode or "single",
            minimum_reviewed_seconds=minimum_reviewed_seconds,
            quality_minimum_reason=quality_minimum_reason,
        )
    if (
        weekly_mode is not None
        or minimum_reviewed_seconds is not None
        or quality_minimum_reason is not None
    ):
        raise DailySessionError("--weekly-mode é exclusivo do perfil Berto.")
    minutes = validate_target_minutes(target_min)

    def fetch(live_id: str, session_dir: Path) -> dict:
        async def own(target: str) -> bool:
            client = await _read_client()
            channel = await client.get_authenticated_channel()
            rows = await client.list_live_broadcasts(broadcast_id=target)
            return bool(rows and channel.youtube_channel_id == store.channel_id)

        return fetch_own_vod(
            live_id,
            session_dir,
            verify_owner=lambda target: asyncio.run(own(target)),
            wait_seconds=0,
        )

    return prepare_gameplay_gigante(
        store, ids, target_minutes=minutes, reopen=reopen, fetch_vod=fetch, focus=focus
    )


def _art_headline(context: dict) -> str:
    from src.application.services.daily_title import _short_clause

    for field in ("hook", "scenario", "campaign"):
        if value := _short_clause(context.get(field) or "", limit=28):
            return value
    return "Ao vivo" if not context.get("map") else "Operação em"


def _fit_cover(path: Path, directory: Path, kind: str, attestation_file) -> Path:
    """Crop/convert the creator's image for YouTube; an attested file is never altered."""
    if attestation_file:
        return path
    from src.application.services.daily_cover_fit import fit_cover

    try:
        return fit_cover(Path(path), directory, "short" if kind == "short" else "live")
    except ValueError as exc:
        raise DailySessionError(str(exc)) from exc


def _show_cover_prompt(art: dict, directory: Path) -> None:
    """Print the one cover prompt to paste in ChatGPT/Gemini when no image was generated."""
    if not isinstance(art, dict) or art.get("status") == "GENERATED" or not art.get("prompt"):
        return
    line = "=" * 78
    own = art.get("own_image")
    click.echo(
        f"\n{line}\n COLE ESTE PROMPT NO CHATGPT OU NO GEMINI PARA GERAR A CAPA DA LIVE\n{line}\n",
        err=True,
    )
    if own:
        click.echo(f"(Anexe também a sua imagem: {own})\n", err=True)
    click.echo(art["prompt"], err=True)
    click.echo(
        f"\n{line}\nDepois salve a imagem e diga: anexar thumbnail <arquivo>"
        f"\n(o prompt também ficou salvo em {directory / 'thumbnail-prompt.md'})\n{line}\n",
        err=True,
    )


def _channel_cover_style(game: str) -> str | None:
    """Spec 018 (T16): the profile's ``thumbnail.estilo``, only for the Arma Reforger universe."""
    from src.application.services import daily_epic_prompt

    style = load_channel_profile().thumbnail_style
    if style and daily_epic_prompt.resolve_universe(game) == daily_epic_prompt.ARMA_UNIVERSE:
        return style
    return None


def _study_copy(copy: dict, texts, game: str) -> dict:
    """Spec 018 (T16), estilo ``estudo_018``: letreiro curto (o primeiro texto que render), sem
    primeira linha e de dia (noite vira dia_destruido)."""
    from src.application.services.daily_cover_flow import short_headline

    headline = None
    for text in texts:
        if text and (headline := short_headline(str(text), game)):
            break
    updated = {**copy, "linha1": ""}
    if headline:
        updated["linha2"] = headline
    if updated.get("clima") == "noite":
        updated["clima"] = "dia_destruido"
    return updated


def _auto_art(
    workflow, store, session_id: str, *, mode: str = "ia_automatica", own_image: str | None = None
) -> dict:
    """Try to generate the epic live cover by AI (spec 004); never raises, falls back to the prompt.

    Spec 016: in ``prompt_epico`` and ``imagem_propria`` modes no image API is called;
    the prompt is written for the creator to paste in ChatGPT/Gemini.
    """
    from PIL import Image

    from src.application.services import daily_art, daily_epic_prompt, daily_thumbnail_ledger
    from src.infrastructure.imaging.metrics import dhash

    try:
        state = store.load(session_id)
        directory = store.directory(session_id)
        context = state["context"]
        storage = Path(os.getenv("STORAGE_PATH", "storage")).resolve()
        try:
            from src.application.services.daily_title import is_live_title
            from src.infrastructure.youtube.thumbnail_fetch import fetch_official_thumbnail

            summary_path = directory / "research-summary.json"
            own_history = (
                read_json(summary_path).get("own_history", []) if summary_path.is_file() else []
            )
            daily_thumbnail_ledger.seed_from_channel(
                storage,
                own_history,
                fetch=fetch_official_thumbnail,
                hasher=dhash,
                is_live_title=is_live_title,
            )
        except Exception:  # seeding is best-effort memory
            pass
        avoid = daily_thumbnail_ledger.recent_entries(storage, 5)
        recent_hashes = [int(row["dhash"]) for row in avoid if row.get("dhash") is not None]
        # Spec 018: the live's game picks the universe; the Arma references (epic covers and the
        # GPNVG-18 sheet) only go to Arma Reforger.
        game = str(context.get("game") or load_channel_profile().game)
        arma = daily_epic_prompt.resolve_universe(game) == daily_epic_prompt.ARMA_UNIVERSE
        refs = (
            [
                path.read_bytes()
                for path in sorted(Path("assets/thumbnail_references").glob("epic_*.png"))
            ]
            if arma
            else []
        )
        nvg_refs = daily_epic_prompt.nvg_reference_images(storage) if arma else []
        # A live has no title: its hook, campaign and map name the scene (spec 018).
        live_title = " ".join(
            str(context.get(k) or "") for k in ("hook", "campaign", "map")
        ).strip()
        style = _channel_cover_style(game)

        async def run():
            from src.infrastructure.ai.registry import ProviderRegistry
            from src.infrastructure.secrets import get_secret_provider

            registry = ProviderRegistry(get_secret_provider())
            try:
                llm = await registry.primary_text()
            except Exception:
                llm = None
            copy, source, reason = await daily_epic_prompt.write_daily_copy(
                llm, context, avoid, seed_key=state["date"] + session_id
            )
            scene = daily_epic_prompt.scene_from_title(live_title, game, style=style)
            if scene is not None:
                copy = {**copy, "cena": scene}
            if style == daily_epic_prompt.ESTUDO:
                copy = _study_copy(
                    copy,
                    [
                        context.get("title"),
                        context.get("scenario"),
                        context.get("map"),
                        context.get("hook"),
                    ],
                    game,
                )
            prompt = daily_epic_prompt.build_epic_prompt(
                copy,
                context,
                with_reference=bool(refs) and mode == "ia_automatica",
                own_image=Path(own_image).name if own_image else None,
                with_nvg_reference=bool(nvg_refs) and mode == "ia_automatica",
                game=game,
                style=style,
            )
            providers = await registry.image_providers() if mode == "ia_automatica" else []
            result = await daily_art.generate_daily_art(
                prompt=prompt,
                references=refs + (nvg_refs if mode == "ia_automatica" else []),
                providers=providers,
                recent_hashes=recent_hashes,
                out_path=directory / "thumbnail-auto.jpg",
                headline=copy["linha2"],
                game_label="",
                live=True,
                compose=daily_art.crop_to_canvas,
                text_by_ai=True,
            )
            return copy, source, reason, prompt, result

        copy, source, reason, prompt, result = asyncio.run(run())
        (directory / "thumbnail-prompt.md").write_text(
            "# Prompt da capa épica do dia\n\n"
            f"Fonte da copy: {source}" + (f" (motivo: {reason})" if reason else "") + "\n\n"
            f"Layout: {copy.get('layout')}\nTipografia: {copy.get('tipo')}\nSelo: {copy.get('selo')}\n"
            f"Arma: {copy.get('arma')}\n"
            f"Cena: {copy['cena']}\nClima: {copy['clima']}\n"
            f"Linha 1: {copy['linha1']}\nLinha 2: {copy['linha2']}\nLinha 3: {copy['linha3']}\n\n"
            f"## Prompt\n\n{prompt}\n",
            encoding="utf-8",
        )
        result = {
            **result,
            "prompt": prompt,
            "copy": copy,
            "copy_source": source,
            "copy_reason": reason,
        }
        if style:
            # Spec 018 (T16): the live's package and attestation carry the style they were made in.
            result["style_version"] = style
            if isinstance(result.get("attestation"), dict):
                result["attestation"] = {**result["attestation"], "style_version": style}
        if mode != "ia_automatica":
            result["status"] = "PROMPT_PARA_COLAR"
            result["own_image"] = own_image
        entry = {
            "key": f"generated:{session_id}",
            "source": "generated",
            "date": state["date"],
            "session_id": session_id,
            "cena": copy["cena"],
            "clima": copy["clima"],
            "linha1": copy["linha1"],
            "linha2": copy["linha2"],
            "linha3": copy["linha3"],
            "layout": copy.get("layout"),
            "tipo": copy.get("tipo"),
            "arma": copy.get("arma"),
            "prompt": prompt,
            "provider": None,
        }
        if result["status"] == "GENERATED":
            workflow.attach_art(
                session_id,
                path=Path(result["path"]),
                kind="live",
                candidate_id=None,
                attestation=result["attestation"],
                owner_confirmed=False,
            )
            entry["provider"] = result["provider"]
            entry["image_sha256"] = result.get("sha256")
            entry["dhash"] = dhash(Image.open(result["path"]))
        daily_thumbnail_ledger.record(storage, entry)
        return result
    except Exception as exc:  # art must never break preparation
        return {"status": "FALLBACK_PROMPT", "reasons": [f"{type(exc).__name__}: {str(exc)[:160]}"]}


def _optimize(
    store, channel: str, video_id: str, game: str | None, sources, wait_seconds: int
) -> dict:
    """`otimizar o vídeo`: prepare from real content, then apply with readback (one order)."""
    _optimize_prepare(store, channel, video_id, game, sources, wait_seconds)
    return _optimize_apply(store, channel, video_id)


def _optimize_workdir(store: DailySessionStore, video_id: str) -> Path:
    return store.root.parent / "optimizations" / video_id


def _file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _optimize_prepare(
    store,
    channel: str,
    video_id: str,
    game: str | None,
    sources,
    wait_seconds: int,
    *,
    so_titulo: bool = False,
    title: str | None = None,
    texto_proprio: Path | None = None,
    so_links: bool = False,
) -> dict:
    """`preparar otimização do vídeo`: package and cover from real content. No order, no write.

    Records the reviewed package (path and sha256) in `latest.json` for `aplicar otimização`.
    With `so_titulo` only the title changes: no download, no analysis, cover kept.
    With `texto_proprio` the title, description and tags come from a reviewed JSON file.
    """
    from src.application.services import daily_media, daily_optimize
    from src.application.services.daily_vod import fetch_own_vod
    from src.application.services.series_templates import SeriesTemplates

    if so_titulo and not (title or "").strip():
        raise DailySessionError('Use --so-titulo com --title "<título novo>".')
    client = asyncio.run(_read_client())
    own = asyncio.run(client.get_authenticated_channel())
    if own.youtube_channel_id != channel:
        raise DailySessionError("A conta conectada pertence a outro canal.")
    workdir = _optimize_workdir(store, video_id)

    if texto_proprio:
        try:
            own_text = json.loads(Path(texto_proprio).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DailySessionError(f"Não consegui ler o texto próprio: {exc}") from exc
        if not isinstance(own_text, dict):
            raise DailySessionError(
                "O texto próprio deve ser um JSON com title, description e tags."
            )
        prepared = daily_optimize.prepare_own_text(
            video_id, channel_id=channel, client=client, workdir=workdir, text=own_text
        )
        art = {"status": "SKIPPED", "reasons": ["--texto-proprio: a capa atual é mantida"]}
    elif so_links:
        prepared = daily_optimize.prepare_links_only(
            video_id, channel_id=channel, client=client, workdir=workdir
        )
        art = {"status": "SKIPPED", "reasons": ["--so-links: a capa atual é mantida"]}
    elif so_titulo:
        prepared = daily_optimize.prepare_title_only(
            video_id, channel_id=channel, client=client, workdir=workdir, title=title or ""
        )
        art = {"status": "SKIPPED", "reasons": ["--so-titulo: a capa atual é mantida"]}
    else:
        details = asyncio.run(client.get_video_details(video_id))
        detected = game or (
            (
                SeriesTemplates.load().match(
                    f"{details.get('title', '')} {' '.join(details.get('tags') or [])}"
                )
                or {}
            ).get("display_name")
        )
        if not detected:
            raise DailySessionError("Jogo não identificado pelo título; informe --game.")

        def research(ctx: dict) -> dict:
            try:
                from src.application.services.daily_research import collect_daily_research

                return asyncio.run(
                    collect_daily_research(
                        client,
                        channel_id=channel,
                        game=detected,
                        platform=load_channel_profile().platform,
                    )
                )
            except Exception:  # research is best-effort evidence; content analysis is mandatory
                return {}

        import threading

        try:
            analysis_timeout = float(os.getenv("OPTIMIZE_ANALYSIS_TIMEOUT_S", "900"))
        except ValueError:
            analysis_timeout = 0.0
        if analysis_timeout <= 0:
            raise DailySessionError(
                "OPTIMIZE_ANALYSIS_TIMEOUT_S deve ser um número de segundos maior que zero."
            )

        def limited_analysis(media, analysis_dir, context):
            # Limite real: a análise roda numa thread e o comando devolve o controle no prazo.
            # Thread daemon: se a análise continuar presa, ela segue em segundo plano sem
            # segurar o encerramento do processo (aceitável; o resultado é descartado).
            outcome: dict = {}
            finished = threading.Event()

            def target() -> None:
                try:
                    outcome["value"] = daily_media._analysis(media, analysis_dir, context)
                except BaseException as exc:  # repassado ao chamador abaixo
                    outcome["error"] = exc
                finally:
                    finished.set()

            threading.Thread(target=target, daemon=True, name="optimize-analysis").start()
            if not finished.wait(analysis_timeout):
                raise DailySessionError(
                    f"A análise do vídeo passou de {analysis_timeout / 60:g} minutos; "
                    "use `--so-titulo --title ...` para trocar só o título, "
                    "ou aumente OPTIMIZE_ANALYSIS_TIMEOUT_S."
                )
            if "error" in outcome:
                raise outcome["error"]
            return outcome["value"]

        prepared = daily_optimize.prepare_optimization(
            video_id,
            channel_id=channel,
            client=client,
            workdir=workdir,
            game=detected,
            source=sources[0] if sources else None,
            fetch_source=lambda vid, wd: fetch_own_vod(
                vid, wd, verify_owner=lambda _id: True, wait_seconds=wait_seconds
            ),
            analyze=limited_analysis,
            research=research,
        )
        art = _optimize_art(prepared, detected, workdir)
    package = prepared["package"]
    summary = {
        "status": "READY_FOR_REVIEW",
        "video_id": video_id,
        "package": prepared["package_path"],
        "before": package["report"]["before"],
        "after": {k: package[k] for k in ("title", "description", "tags")},
        "art": art,
    }
    latest = {**summary, "package_sha256": _file_sha256(Path(prepared["package_path"]))}
    (workdir / "latest.json").write_text(
        json.dumps(latest, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return summary


def _optimize_apply(store, channel: str, video_id: str) -> dict:
    """`aplicar otimização do vídeo`: applies only the package reviewed by `preparar`."""
    from src.application.services import daily_optimize
    from src.application.services.daily_publication import DailyPublication

    client = asyncio.run(_read_client())
    own = asyncio.run(client.get_authenticated_channel())
    if own.youtube_channel_id != channel:
        raise DailySessionError("A conta conectada pertence a outro canal.")
    latest_path = _optimize_workdir(store, video_id) / "latest.json"
    if not latest_path.is_file():
        raise DailySessionError(
            "Sem otimização preparada para este vídeo: prepare a otimização antes."
        )
    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    package_path = Path(latest["package"])
    if not package_path.is_file() or _file_sha256(package_path) != latest.get("package_sha256"):
        raise DailySessionError("O pacote mudou depois da revisão; prepare de novo.")
    package = json.loads(package_path.read_text(encoding="utf-8"))
    state = daily_optimize.synthetic_state(package)
    publication = _publication(DailyPublication, store)
    order_id = publication.register_optimization(state=state, package_path=str(package_path))
    applied = publication.apply_optimization(order_id=order_id, state=state, video_id=video_id)
    return {
        "run_id": state["session_id"],
        "status": applied["status"],
        "video_id": video_id,
        "order_id": order_id,
        "package": str(package_path),
        "before": latest["before"],
        "after": latest["after"],
        "art": latest["art"],
        "result": applied,
    }


def _optimize_art(prepared: dict, game: str, workdir: Path) -> dict:
    """Spec 002 RF-13 (D-05): a new cover in the references' pattern for the video.

    On success the art is bound by hash into a new package file (so the ledger
    authorizes `set_thumbnail`); on failure the current cover stays and the exact
    prompt is returned. Never raises.
    """
    import contextlib
    import hashlib as _hashlib
    from zoneinfo import ZoneInfo

    from PIL import Image

    from src.application.services import daily_art, daily_epic_prompt, daily_thumbnail_ledger
    from src.application.services.daily_research import _title_hook
    from src.infrastructure.imaging.metrics import dhash

    if os.getenv("DAILY_ART_AI", "1") == "0":
        return {"status": "SKIPPED", "reasons": ["DAILY_ART_AI=0"]}
    package = prepared["package"]
    title = str(package.get("title") or "")
    headline = _title_hook(title, game) or title
    video_key = str(package.get("existing_video_id") or title)
    storage = Path(os.getenv("STORAGE_PATH", "storage")).resolve()
    context = {
        "game": game,
        "platform": load_channel_profile().platform,
        "scenario": title,
        "hook": headline,
    }
    # Spec 018 (T16): the channel's cover style, when the profile sets it (Arma Reforger only).
    style = _channel_cover_style(game)
    try:
        # Spec 017: same grammar and universe as the live cover (spec 014), seal GAMEPLAY.
        avoid = daily_thumbnail_ledger.recent_entries(storage, 5)
    except Exception:
        avoid = []
    recent_hashes = [int(row["dhash"]) for row in avoid if row.get("dhash") is not None]

    async def run():
        from src.infrastructure.ai.registry import ProviderRegistry
        from src.infrastructure.secrets import get_secret_provider

        registry = ProviderRegistry(get_secret_provider())
        # Deterministic copy from the bank: no text-LLM cost and nothing printed by a provider.
        copy, _source, _reason = await daily_epic_prompt.write_daily_copy(
            None, context, avoid, seed_key=f"optimize:{video_key}"
        )
        scene = daily_epic_prompt.scene_from_title(title, game, style=style)
        if scene is not None:
            copy = {**copy, "cena": scene}
        if style == daily_epic_prompt.ESTUDO:
            copy = _study_copy(copy, [title], game)
        # GPNVG-18 is an Arma Reforger item (spec 018): its reference sheet only goes to that universe.
        nvg_refs = (
            daily_epic_prompt.nvg_reference_images(storage)
            if daily_epic_prompt.resolve_universe(game) == daily_epic_prompt.ARMA_UNIVERSE
            else []
        )
        prompt = daily_epic_prompt.build_epic_prompt(
            copy, context, kind="video", with_nvg_reference=bool(nvg_refs), game=game, style=style
        )
        providers = await registry.image_providers()
        result = await daily_art.generate_daily_art(
            prompt=prompt,
            references=nvg_refs,
            providers=providers,
            recent_hashes=recent_hashes,
            out_path=workdir / "thumbnail-optimize.jpg",
            headline=copy["linha2"],
            game_label="",
            live=False,
            compose=daily_art.crop_to_canvas,
            text_by_ai=True,
        )
        result.setdefault("prompt", prompt)
        return copy, prompt, result

    result: dict
    copy: dict = {}
    try:
        copy, _prompt, result = asyncio.run(run())
    except Exception as exc:
        result = {"status": "FALLBACK_PROMPT", "reasons": [f"{type(exc).__name__}: {exc}"[:200]]}
    if style:
        result["style_version"] = style
    if result.get("status") != "GENERATED":
        return result
    with contextlib.suppress(Exception):  # memory of covers is best-effort
        daily_thumbnail_ledger.record(
            storage,
            {
                "key": f"generated:optimize:{video_key}",
                "source": "generated",
                "date": datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat(),
                "session_id": f"optimize:{video_key}",
                "cena": copy.get("cena"),
                "clima": copy.get("clima"),
                "linha1": copy.get("linha1"),
                "linha2": copy.get("linha2"),
                "linha3": copy.get("linha3"),
                "layout": copy.get("layout"),
                "tipo": copy.get("tipo"),
                "arma": copy.get("arma"),
                "prompt": result.get("prompt"),
                "dhash": dhash(Image.open(result["path"])),
            },
            provider=result.get("provider"),
            image_sha256=result.get("sha256"),
            kind="video",
        )
    package = {
        **package,
        "thumbnail_path": result["path"],
        "thumbnail_sha256": result["sha256"],
        "thumbnail_policy": "custom",
    }
    body = json.dumps(package, ensure_ascii=False, indent=2)
    path = workdir / f"package-{_hashlib.sha256(body.encode()).hexdigest()[:16]}.json"
    path.write_text(body, encoding="utf-8")
    prepared.update(package=package, package_path=str(path))
    return result


def _publication(publication_class, store: DailySessionStore):
    return publication_class(store=store)


def register(cli: click.Group) -> None:
    from src.interfaces.cli.short_review_commands import short_review

    cli.add_command(daily)
    cli.add_command(short_review)
