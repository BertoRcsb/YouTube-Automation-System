"""Spec 017: ordens de melhoria contínua (capas, ordem permanente e rotina diária).

Só orquestra serviços que já existem. Quem escreve no canal continua sendo o
``PublicationGateway`` (``DailyPublication.apply_cover``), sempre com ordem no
``OrderLedger``, snapshot e readback. Os agentes (Hermes, Claude, Codex) só chamam
estas ordens pela CLI.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import click

from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_session_store import DailySessionError

if TYPE_CHECKING:
    from src.application.services.daily_cover_flow import RefineFn
    from src.application.services.image_refine import RefineResult
    from src.application.services.standing_order import StandingOrderStore

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
DEFAULT_COVERS_PER_RUN = 5


def _inventory(storage: Path) -> Path:
    return storage / "channel_inventory"


def _now() -> datetime:
    return datetime.now(SAO_PAULO)


def _fetch_cover(video: dict) -> bytes | None:
    """Download the official public cover (read-only); ``None`` when it cannot be read."""
    from src.infrastructure.youtube.thumbnail_fetch import fetch_official_thumbnail

    url = video.get("cover_url")
    if not url:
        return None
    try:
        return fetch_official_thumbnail(url)
    except Exception:
        return None


def _own_channel(read_client: Callable, channel: str) -> tuple[Any, Any]:
    client = asyncio.run(read_client())
    own = asyncio.run(client.get_authenticated_channel())
    if own.youtube_channel_id != channel:
        raise DailySessionError("A conta conectada pertence a outro canal.")
    return client, own


def _load_videos(storage: Path) -> dict[str, dict]:
    path = _inventory(storage) / "videos.json"
    if not path.is_file():
        return {}
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(row["id"]): row for row in rows if isinstance(row, dict) and row.get("id")}


def _recent_hashes(storage: Path) -> list[int]:
    from src.application.services import daily_thumbnail_ledger

    try:
        rows = daily_thumbnail_ledger.recent_entries(storage, 5)
    except Exception:
        return []
    return [int(row["dhash"]) for row in rows if row.get("dhash") is not None]


# --- covers -----------------------------------------------------------------------


def cover_audit(storage: Path, channel: str, read_client: Callable) -> dict:
    """`auditar as capas`: read-only on the channel; writes the local inventory."""
    from src.application.services.daily_cover_flow import list_videos_for_audit, run_audit

    client, own = _own_channel(read_client, channel)
    videos = asyncio.run(list_videos_for_audit(client, own.uploads_playlist_id))
    inventory = _inventory(storage)
    inventory.mkdir(parents=True, exist_ok=True)
    (inventory / "videos.json").write_text(
        json.dumps(videos, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = run_audit(storage, videos, fetch_cover=_fetch_cover)
    click.echo(
        f"{summary['total']} vídeos auditados · {summary['desatualizadas']} com capa fora do padrão "
        f"(live e vídeo) · {summary['shorts_fora']} Shorts (capa de Short é tarefa do Studio).",
        err=True,
    )
    return summary


def _image_providers() -> list:
    from src.infrastructure.ai.registry import ProviderRegistry
    from src.infrastructure.secrets import get_secret_provider

    return asyncio.run(ProviderRegistry(get_secret_provider()).image_providers())


def _nvg_instructions() -> str | None:
    """Ordem do dono de 2026-12-11: o óculos (GPNVG-18) é o que o Gemini desenhou; o refino nunca mexe nele."""
    return (
        "The night vision goggles on the helmet are locked by the owner: do not redraw, resize, move, "
        "recolor or 'fix' them in any way; leave them exactly as in ref_0.png."
    )


def _refiner_for(providers: list) -> RefineFn:
    """Refino da imagem do Gemini (spec 017): o Codex CLI, se estiver entre os provedores."""
    refiner = next((p for p in providers if getattr(p, "name", "") == "codex"), None)
    extra = _nvg_instructions()

    async def refine(
        image_bytes: bytes, *, protect: Sequence[Sequence[float]] | None = None
    ) -> RefineResult:
        from src.application.services.image_refine import refine_image

        return await refine_image(
            image_bytes, refiner=refiner, extra_instructions=extra, protect=protect
        )

    return refine


def cover_prepare(
    storage: Path,
    channel: str,
    quantity: int | None,
    *,
    video_ids: list[str] | None = None,
    style: str | None = None,
) -> dict:
    """`preparar capas`: local; generates new covers and READY_FOR_REVIEW packages.

    ``video_ids`` (spec 018, T15) limits it to those videos; ``style`` picks a cover style.
    """
    from src.application.services.daily_cover_audit import CoverAudit
    from src.application.services.daily_cover_flow import prepare_covers
    from src.application.services.daily_epic_prompt import ESTUDO

    doc = CoverAudit(path=_inventory(storage) / "covers.json").load()
    if not doc.get("videos"):
        raise DailySessionError("Nenhuma auditoria encontrada. Rode `auditar as capas` primeiro.")
    videos = _load_videos(storage)
    profile = load_channel_profile()
    providers = _image_providers()

    async def run_prepare() -> dict:
        # Spec 018 (T32): o letreiro do estudo_018 pode vir da IA de texto; sem ela, segue sem IA.
        text_llm = None
        if style == ESTUDO:
            try:
                text_llm = await TEXT_VARIANTS_LLM_FACTORY()
            except Exception:  # sem IA de texto o letreiro cai no banco; nada de detalhe de chave
                text_llm = None
        return await prepare_covers(
            storage,
            audit_doc=doc,
            videos_by_id=videos,
            providers=providers,
            fetch_cover=_fetch_cover,
            channel_id=channel,
            quantity=quantity or DEFAULT_COVERS_PER_RUN,
            platform=profile.platform,
            game=profile.game,
            recent_hashes=_recent_hashes(storage),
            refine=_refiner_for(providers),
            auto_generate=os.getenv("CAPA_GERACAO_AUTOMATICA", "0") == "1",
            video_ids=video_ids,
            style=style,
            text_llm=text_llm,
        )

    # Without an automatic generator the Gemini lane still works: the inbox gets the prompt and
    # the reference sheet, and `receber capas` picks up what the owner saves there.
    result = asyncio.run(run_prepare())
    inbox = storage / "cover_inbox"
    result["caixa_gemini"] = str(inbox)
    if not providers:
        result["aviso"] = (
            "Sem gerador automático. Gere as capas de graça no app do Gemini com o prompt.md e a "
            "referencia.png de cada pasta da caixa e rode `receber capas`."
        )
    return result


def cover_receive(storage: Path, channel: str) -> dict:
    """`receber capas`: local; turns the Gemini images the owner saved in cover_inbox into packages."""
    from src.application.services.daily_cover_audit import CoverAudit
    from src.application.services.daily_cover_flow import receive_covers

    doc = CoverAudit(path=_inventory(storage) / "covers.json").load()
    videos = _load_videos(storage)
    return asyncio.run(
        receive_covers(
            storage,
            audit_doc=doc,
            videos_by_id=videos,
            channel_id=channel,
            refine=_refiner_for(_image_providers()),
        )
    )


def apply_prepared_covers(
    storage: Path,
    publication: Callable,
    *,
    allow: Callable[[dict], tuple[bool, str]] | None = None,
    on_applied: Callable[[dict, dict], None] | None = None,
) -> dict:
    """Apply every prepared cover package, one ledger order each (never metadata or visibility)."""
    from src.application.services.daily_cover_audit import CoverAudit
    from src.application.services.daily_cover_flow import load_cover_packages, mark_package_applied
    from src.application.services.daily_optimize import synthetic_state

    packages = load_cover_packages(storage / "cover_packages")
    if not packages:
        return {"status": "NADA_A_APLICAR", "aplicadas": [], "falhas": [], "recusadas": []}
    service = publication()
    audit = CoverAudit(path=_inventory(storage) / "covers.json")
    applied: list[dict] = []
    failed: list[dict] = []
    refused: list[dict] = []
    for path in packages:
        video_id = path.parent.name
        try:
            package = json.loads(path.read_text(encoding="utf-8"))
            video_id = str(package.get("existing_video_id"))
            if allow is not None:
                ok, reason = allow(package)
                if not ok:
                    refused.append({"video_id": video_id, "motivo": reason})
                    continue
            sha256 = str(package["thumbnail_sha256"])
            state = synthetic_state(package)
            order_id = service.register_cover(state=state, package_path=str(path))
            result = service.apply_cover(order_id=order_id, state=state, video_id=video_id)
        except Exception as exc:  # one video (or a malformed package) never blocks the others
            failed.append(
                {"video_id": video_id, "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
            )
            continue
        if result.get("status") != "VERIFIED":
            failed.append(
                {"video_id": video_id, "motivo": result.get("reason") or result.get("status")}
            )
            continue
        row = {"video_id": video_id, "order_id": order_id, "sha256": sha256}
        applied.append(row)
        # The cover is already live and verified: local bookkeeping must never undo or hide that.
        # A retry is safe (the finalized order answers "idempotent").
        try:
            mark_package_applied(path, {**result, "order_id": order_id})
            audit.mark_applied(video_id, sha256=sha256, order_id=order_id)
            if on_applied is not None:
                on_applied(package, row)
        except Exception as exc:
            row["aviso"] = (
                f"capa aplicada, registro local falhou: {type(exc).__name__}: {str(exc)[:160]}"
            )
    status = "APLICADO" if applied and not failed else ("PARCIAL" if applied else "NADA_APLICADO")
    return {"status": status, "aplicadas": applied, "falhas": failed, "recusadas": refused}


def _restore_covers_entry(storage: Path, video_id: str, style: str | None) -> None:
    """Volta o estilo da capa no covers.json ao que era antes da troca, sem o atestado spec014."""
    from src.application.services.daily_cover_audit import CoverAudit

    audit = CoverAudit(path=_inventory(storage) / "covers.json")
    videos = audit.load()["videos"]
    entry = dict(videos.get(video_id) or {})
    entry["style"] = style or "desconhecido"
    entry["style_source"] = "restauracao"
    entry["style_confidence"] = 1.0
    entry.pop("applied", None)
    videos[video_id] = entry
    audit.save({"videos": videos})


def cover_undo(storage: Path, video_id: str, publication: Callable) -> dict:
    """`desfazer capa <vídeo>`: volta a capa antiga guardada, numa ordem própria e sem experimento.

    Monta o pacote de restauração (``style_version`` "restauracao") a partir de
    ``previous-cover.jpg`` e aplica só esse pacote, na mesma sequência de
    ``apply_prepared_covers`` (registro, aplicação com readback e ``applied.json``).
    Não usa o ``mark_applied`` da auditoria: ele marcaria a capa antiga como spec014.
    """
    from src.application.services.daily_cover_flow import _finish_package, mark_package_applied
    from src.application.services.daily_optimize import synthetic_state

    storage = Path(storage)
    folder = storage / "cover_packages" / video_id
    old_path = folder / "previous-cover.jpg"
    if not old_path.is_file():
        raise DailySessionError("sem capa antiga guardada para este vídeo")
    current_path = folder / "cover-new.jpg"
    before_path = current_path if current_path.is_file() else old_path

    packages = sorted(folder.glob("package-*.json"), key=lambda p: (p.stat().st_mtime, p.name))
    last: dict = {}
    if packages:
        try:
            last = json.loads(packages[-1].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}
    report_value = last.get("report")
    report = report_value if isinstance(report_value, dict) else {}
    video = _load_videos(storage).get(video_id) or {}
    # The package does not store live/video; the inventory format is what prepare_covers used.
    kind = "video" if video.get("format") == "video" else "live"

    restore_path = folder / "cover-restore.jpg"
    restore_path.write_bytes(old_path.read_bytes())
    package_path, package = _finish_package(
        storage=storage,
        video_id=video_id,
        kind=kind,
        channel_id=str(last.get("channel_id") or ""),
        title=str(report.get("video_title") or video.get("title") or ""),
        before_style=None,
        previous=before_path.read_bytes(),
        previous_path=before_path,
        final_path=restore_path,
        provider="restauracao",
        prompt="",
        copy_doc={},
        extra={"style_version": "restauracao", "restauracao": True},
    )

    service = publication()
    state = synthetic_state(package)
    try:
        order_id = service.register_cover(state=state, package_path=str(package_path))
        result = service.apply_cover(order_id=order_id, state=state, video_id=video_id)
    except Exception as exc:  # the owner sees the reason; nothing else is touched
        return {
            "status": "FALHOU",
            "video_id": video_id,
            "order_id": None,
            "motivo": f"{type(exc).__name__}: {str(exc)[:200]}",
        }
    if result.get("status") != "VERIFIED":
        return {
            "status": result.get("status") or "NAO_VERIFICADO",
            "video_id": video_id,
            "order_id": order_id,
            "motivo": result.get("reason"),
        }
    out: dict[str, Any] = {"status": "VERIFIED", "video_id": video_id, "order_id": order_id}
    # The restored cover is already live and verified: local bookkeeping never undoes that.
    try:
        mark_package_applied(package_path, {**result, "order_id": order_id})
        _restore_covers_entry(storage, video_id, report.get("before_style"))
    except Exception as exc:
        out["aviso"] = (
            f"capa restaurada, registro local falhou: {type(exc).__name__}: {str(exc)[:160]}"
        )
    return out


# --- experiments (spec 017, aprendizado-experimentos) -------------------------------


async def _analytics_source():
    """Real metrics source: the owner's Analytics, read-only."""
    from src.application.services.learning.experiment_loop import AnalyticsMetricsSource
    from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
    from src.interfaces.cli.daily_commands import _read_client

    client = await _read_client()
    return AnalyticsMetricsSource(YouTubeAnalyticsClient(client.credentials))


# Tests replace this with a fake; never reaches the network from the suite.
METRICS_SOURCE_FACTORY: Callable[[], Any] = _analytics_source


# None = config/knowledge/learned_patterns.yaml (the file the generators read). Tests point it
# at a temporary file.
PATTERNS_PATH: Path | None = None


def _learning_dir(storage: Path) -> Path:
    return storage / "learning"


def open_cover_experiments(storage: Path, applied: list[tuple[dict, dict]]) -> dict:
    """Open one 7-day "before × after" experiment per cover applied and verified."""
    from src.application.services.learning.experiment_loop import open_after_apply

    if not applied:
        return {"status": "NADA_A_ABRIR", "abertos": [], "sem_abrir": []}

    async def go() -> list[dict]:
        source = await METRICS_SOURCE_FACTORY()
        results = []
        for package, row in applied:
            style = package.get("style_version")
            result = await open_after_apply(
                _learning_dir(storage),
                source=source,
                video_id=row["video_id"],
                kind="cover",
                before_sha256=str(package.get("previous_cover_sha256") or ""),
                after_sha256=str(row.get("sha256") or ""),
                applied_at=_now(),
                pattern_id=package.get("pattern_id") or (f"cover:{style}" if style else None),
            )
            results.append({"video_id": row["video_id"], **result})
        return results

    try:
        results = asyncio.run(go())
    except Exception as exc:  # the cover is already live: a failed bookkeeping never undoes it
        return {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
    opened = [r for r in results if r.get("status") == "ABERTO"]
    return {
        "status": "ABERTO" if opened else "SEM_ABRIR",
        "abertos": opened,
        "sem_abrir": [r for r in results if r.get("status") != "ABERTO"],
    }


def close_experiments(storage: Path) -> dict:
    """Close every experiment whose window ended. A rollback verdict is only reported."""
    from src.application.services.learned_patterns import LearnedPatterns
    from src.application.services.learning.experiment_loop import close_due

    async def go() -> dict:
        source = await METRICS_SOURCE_FACTORY()
        return await close_due(
            _learning_dir(storage),
            source=source,
            now=_now(),
            patterns=LearnedPatterns(PATTERNS_PATH),
        )

    try:
        report = asyncio.run(go())
    except Exception as exc:
        return {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
    if report.get("rollback"):
        report["aviso"] = (
            "Piora crítica medida: a capa antiga está guardada em storage/cover_packages/<vídeo>/; "
            "o desfazer automático pede a ordem do dono (nenhuma troca foi feita)."
        )
    report["status"] = "OK" if not report.get("erros") else "PARCIAL"
    return report


# --- market study (skills mercado-que-funciona + capas-que-funcionam) ---------------


def _thumb_url(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


async def _collect_research(channel: str, game: str, platform: str) -> dict:
    """Public, read-only research of 10 BR + 10 international channels (YouTube Data API)."""
    from src.application.services.daily_research import collect_daily_research
    from src.interfaces.cli.daily_commands import _read_client

    client = await _read_client()
    return await collect_daily_research(client, channel_id=channel, game=game, platform=platform)


# Tests replace these; the suite never reaches the network.
RESEARCH_COLLECTOR: Callable[..., Any] = _collect_research


def _fetch_thumb(url: str) -> bytes | None:
    from src.infrastructure.youtube.thumbnail_fetch import fetch_official_thumbnail

    return fetch_official_thumbnail(url)


THUMB_FETCHER: Callable[[str], bytes | None] = _fetch_thumb


async def _channel_service():
    """Service da YouTube Data API (leitura pública de canais e vídeos)."""
    from src.interfaces.cli.daily_commands import _read_client

    client = await _read_client()
    return client.service


# Tests replace these; the suite never builds a YouTube service nor spends vidIQ credits.
CHANNEL_SERVICE_FACTORY: Callable[[], Awaitable[Any]] = _channel_service


def _vidiq_client():
    """Cliente real do vidIQ (MCP, async context manager). Só existe com VIDIQ_CREDITS=1."""
    from src.interfaces.cli.vidiq_commands import build_vidiq_client

    if os.getenv("VIDIQ_CREDITS", "").strip().lower() not in {"1", "true", "yes"}:
        raise RuntimeError("vidIQ desligado: falta VIDIQ_CREDITS=1")
    return build_vidiq_client()


# Tests replace this; the suite never builds a vidIQ client nor spends credits.
VIDIQ_CLIENT_FACTORY: Callable[[], Any] = _vidiq_client


def _vidiq_study_client():
    """Cliente real do vidIQ para `estudar o vidiq`. Só é montado com VIDIQ_CREDITS=1."""
    from src.interfaces.cli.vidiq_commands import build_vidiq_client

    return build_vidiq_client()


# Tests replace this; the suite never builds the study client nor spends credits.
VIDIQ_STUDY_CLIENT_FACTORY: Callable[[], Any] = _vidiq_study_client

# Chamadas do estudo: chave = nome do custo em market_study.VIDIQ_TOOL_COSTS; valor = capacidade
# (resolvida para o nome real da tool) e argumentos em PT-BR, como em run_research.
_VIDIQ_STUDY_CALLS: dict[str, tuple[str, Callable[[str], dict]]] = {
    "outliers": (
        "outliers",
        lambda q: {
            "keyword": q,
            "contentType": "long",
            "language": "pt",
            "publishedWithin": "sixMonths",
            "limit": 20,
        },
    ),
    "trending": (
        "trending_videos",
        lambda q: {
            "videoFormat": "long",
            "titleQuery": q,
            "videoTitleLanguage": "pt",
            "limit": 20,
        },
    ),
    "keyword_research": (
        "keyword_research",
        lambda q: {"mode": "research", "keyword": q, "includeRelated": True, "country": "BR"},
    ),
}


def _vidiq_args(schema: dict, desired: dict) -> dict:
    """Só os argumentos que o schema da tool aceita; obrigatório sem valor vira erro explícito."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        return {k: v for k, v in desired.items() if v is not None}
    args = {k: v for k, v in desired.items() if k in props and v is not None}
    for key in (schema.get("required") or []) if isinstance(schema, dict) else []:
        if key in args:
            continue
        spec = props.get(key)
        if isinstance(spec, dict) and "default" in spec:
            args[key] = spec["default"]
        else:
            raise RuntimeError(f"VIDIQ_SCHEMA_ARGUMENT_REQUIRED: {key}")
    return args


def vidiq_tools(game: str, platform: str) -> dict[str, Callable[[], Awaitable[dict]]]:
    """Tools do vidIQ do estudo do jogo principal: outliers, trending e keyword_research.

    Só monta as chamadas; quem decide se roda é o ``CreditBudgetGuard`` do ``market_study``
    (VIDIQ_CREDITS=1 + ledger persistente), e cada tool cobra o próprio custo.
    """
    query = f"{game} {platform}".strip()

    def tool(capability: str, desired: Callable[[str], dict]) -> Callable[[], Awaitable[dict]]:
        async def call() -> dict:
            async with VIDIQ_CLIENT_FACTORY() as client:
                await client.list_tools()
                name = client.capabilities().resolve(capability)
                if name is None:
                    raise RuntimeError(f"capacidade indisponível no vidIQ: {capability}")
                schema = next(
                    (t.input_schema for t in client.discovered_tools() if t.name == name), None
                )
                parsed = await client.call_tool(name, _vidiq_args(schema or {}, desired(query)))
                payload = parsed.as_dict()
                if not isinstance(payload, dict):
                    raise RuntimeError(f"vidIQ {name}: resposta inválida")
                if parsed.is_error and "not enough credits" not in str(payload).lower():
                    raise RuntimeError(f"vidIQ {name}: {parsed.text or 'erro'}")
                return payload

        return call

    return {key: tool(cap, desired) for key, (cap, desired) in _VIDIQ_STUDY_CALLS.items()}


# Grupo de storage/market/channels.json por jogo (prefixos arma_*, gt7_*).
CHANNEL_GROUP_PREFIX = {"arma_reforger": "arma_", "gran_turismo_7": "gt7_"}
CHANNEL_VIDEO_LIMIT = 50


def _game_slug(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")


def _study_games(profile) -> list[tuple[str, str]]:
    """(nome, slug) dos jogos estudados: o do perfil e Gran Turismo 7 quando há template.

    O perfil não traz lista de jogos e nenhum dos dois YAMLs cita o GT7: vale o fallback
    "jogo do perfil + Gran Turismo 7 quando existir template".
    """
    from src.application.services.series_templates import SeriesTemplates

    nomes = [profile.game]
    if SeriesTemplates.load().match("Gran Turismo 7") is not None:
        nomes.append("Gran Turismo 7")
    jogos: list[tuple[str, str]] = []
    for nome in nomes:
        slug = _game_slug(nome)
        if slug not in {s for _, s in jogos}:
            jogos.append((nome, slug))
    return jogos


def _market_channels(storage: Path, slug: str) -> list[tuple[str, dict]]:
    """(grupo, canal) de storage/market/channels.json para o jogo. Sem arquivo, lista vazia."""
    prefix = CHANNEL_GROUP_PREFIX.get(slug)
    path = Path(storage) / "market" / "channels.json"
    if prefix is None or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    grupos = data.get("grupos") if isinstance(data, dict) else None
    if not isinstance(grupos, dict):
        return []
    canais: list[tuple[str, dict]] = []
    for grupo, itens in grupos.items():
        if not str(grupo).startswith(prefix) or not isinstance(itens, list):
            continue
        for canal in itens:
            if isinstance(canal, dict) and canal.get("uploads"):
                canais.append((str(grupo), canal))
    return canais


def _reference_from_video(video: dict, grupo: str) -> dict:
    """Vídeo do T1 no formato de referência do research (sem views vira None, nunca 0)."""
    video_id = str(video["video_id"])
    views = video.get("views")
    published = video.get("published_at")
    return {
        "video_id": video_id,
        "title": video.get("title") or "",
        "channel_id": video.get("channel_id"),
        "channel_title": video.get("channel_title"),
        "market": "BR" if grupo.endswith("_br") else "INT",
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": published.isoformat().replace("+00:00", "Z")
        if isinstance(published, datetime)
        else None,
        "metrics": {
            "views": views,
            "duration_seconds": video.get("duration_seconds"),
            "likes": video.get("likes"),
            "comments": video.get("comments"),
            "status": "AVAILABLE" if views is not None else "UNAVAILABLE",
        },
        "tags": video.get("tags"),
        "thumbnails": None,
        "format_evidence": {
            "format": video.get("format") or "unclassified",
            "basis": "channel_outliers",
        },
    }


async def _channel_references(
    storage: Path, slug: str, now: datetime
) -> tuple[dict, list[dict], list[dict]]:
    """Vídeos recentes dos canais do jogo (T1), como referências BR e internacionais.

    Falha aqui não derruba o estudo: volta um resumo com o status e listas vazias.
    """
    from src.application.services.channel_outliers import fetch_recent_videos, outlier_scores

    canais = _market_channels(storage, slug)
    if not canais:
        return {"status": "SEM_LISTA", "canais": 0}, [], []
    try:
        service = await CHANNEL_SERVICE_FACTORY()
    except Exception as exc:  # noqa: BLE001 - sem canal, o estudo segue só com o research
        return {"status": "ERRO", "motivo": type(exc).__name__}, [], []
    br: list[dict] = []
    intl: list[dict] = []
    videos: list[dict] = []
    erros = 0
    for grupo, canal in canais:
        try:
            rows = await fetch_recent_videos(
                service, str(canal["uploads"]), limit=CHANNEL_VIDEO_LIMIT
            )
        except Exception:  # noqa: BLE001 - um canal com erro não derruba os outros
            erros += 1
            continue
        for row in rows:
            ref = _reference_from_video(row, grupo)
            (br if ref["market"] == "BR" else intl).append(ref)
            videos.append(row)
    scored = outlier_scores(videos, now)
    resumo = {
        "status": "OK" if erros == 0 else "PARCIAL",
        "canais": len(canais),
        "videos": len(videos),
        "erros": erros,
        "outliers": sum(1 for row in scored if row.get("outlier")),
    }
    return resumo, br, intl


def _cover_study(storage: Path, data: dict, today: date) -> dict:
    """Estudo de capas do jogo principal (grava thumbs-<dia>.json; só uma vez por run)."""
    from src.application.services.thumb_market import study_thumbnails

    def as_thumbs(rows: object) -> list[dict]:
        if rows is None:
            return []
        if not isinstance(rows, list):
            raise ValueError("Invalid market thumbnail rows")
        return [
            {"titulo": r.get("titulo"), "canal": r.get("canal"), "url": _thumb_url(r["video_id"])}
            for r in rows or []
            if isinstance(r, dict) and r.get("video_id")
        ]

    try:
        thumbs = study_thumbnails(
            storage,
            outliers=as_thumbs(data.get("outliers")),
            others=as_thumbs(data.get("demais")),
            fetch=THUMB_FETCHER,
            today=today,
        )
        return {k: thumbs.get(k) for k in ("status", "n", "diferencas", "arquivo") if k in thumbs}
    except Exception as exc:  # the cover study never blocks the title/tag study
        return {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}


def market_study(storage: Path, channel: str) -> dict:
    """`estudar o mercado`: read-only. Writes storage/market/ and only CANDIDATE patterns.

    Roda para cada jogo do perfil (Arma Reforger e, com template, Gran Turismo 7). Cada jogo
    grava storage/market/<dia>-<jogo_slug>.json. vidIQ só com VIDIQ_CREDITS=1, e cada tool
    paga o próprio custo no ledger persistente (o jogo principal é o único que usa vidIQ).
    """
    from src.application.services.learned_patterns import LearnedPatterns
    from src.application.services.market_study import study_market
    from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
    from src.infrastructure.vidiq.credit_ledger import CreditLedger
    from src.infrastructure.vidiq.settings import VidIQSettings

    profile = load_channel_profile()
    now = _now()
    today = now.date()
    jogos = _study_games(profile)
    principal = jogos[0][1]
    guard = CreditBudgetGuard(
        policy=CreditPolicy(allow_credit_usage=VidIQSettings().allow_credit_usage),
        persistent_ledger=CreditLedger(),
    )

    async def go() -> dict[str, dict]:
        resultados: dict[str, dict] = {}
        for name, slug in jogos:
            research = await RESEARCH_COLLECTOR(channel, name, profile.platform) or {}
            resumo, br, intl = await _channel_references(storage, slug, now)
            research = {
                **research,
                "brazilian_references": [*(research.get("brazilian_references") or []), *br],
                "international_references": [
                    *(research.get("international_references") or []),
                    *intl,
                ],
            }
            principal_do_jogo = slug == principal
            result = await study_market(
                research=research,
                game=name,
                platform=profile.platform,
                today=today,
                storage=storage,
                patterns=LearnedPatterns(PATTERNS_PATH),
                # Sem VIDIQ_CREDITS=1 nem monta as chamadas: o estudo sai SEM_CREDITO_OU_DESLIGADO.
                vidiq=vidiq_tools(name, profile.platform)
                if principal_do_jogo and VidIQSettings().allow_credit_usage
                else None,
                guard=guard if principal_do_jogo else None,
                file_stem=f"{today.isoformat()}-{slug}",
            )
            resultados[slug] = {**result, "canais": resumo}
        return resultados

    jogos_out = asyncio.run(go())
    try:
        data = json.loads(Path(jogos_out[principal]["path"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        data = {}
    capas = _cover_study(storage, data, today)

    estados = [item.get("status") for item in jogos_out.values()]
    if "ESTUDADO" in estados:
        status = "ESTUDADO"
    elif all(estado == "SEM_DADOS" for estado in estados):
        status = "SEM_DADOS"
    else:
        status = "AMOSTRA_PEQUENA"
    return {"status": status, "jogos": jogos_out, "capas": capas}


def vidiq_study(storage: Path) -> dict:
    """`estudar o vidiq`: parte paga do estudo, até 300 créditos (spec 018, T26a).

    Só com VIDIQ_CREDITS=1; sem ele não monta cliente nem gasta nada. Grava
    storage/market/vidiq-<dia>.json com destaques, nunca a resposta bruta.
    """
    from src.application.services import vidiq_study as study
    from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
    from src.infrastructure.vidiq.credit_ledger import CreditLedger
    from src.infrastructure.vidiq.settings import VidIQSettings

    if not VidIQSettings().allow_credit_usage:
        return study.resultado_desligado()
    hoje = _now().date()
    # max_credits_per_video é o teto por execução do guard: aqui é o teto da ordem inteira.
    guard = CreditBudgetGuard(
        policy=CreditPolicy(allow_credit_usage=True, max_credits_per_video=study.TETO_CREDITOS),
        persistent_ledger=CreditLedger(),
    )

    async def go() -> dict:
        async with VIDIQ_STUDY_CLIENT_FACTORY() as client:
            return await study.estudar_vidiq(client, storage=storage, hoje=hoje, guard=guard)

    return asyncio.run(go())


async def _text_llm() -> Any:
    registry = await _ai_registry()
    return await registry.primary_text()


TEXT_VARIANTS_LLM_FACTORY: Callable[[], Awaitable[Any]] = _text_llm
_HASHTAG_TITULO = re.compile(r"#\w+")


def _recent_short_titles(storage: Path, limite: int = 8) -> list[str]:
    """Títulos dos Shorts mais recentes do inventário, sem hashtags, do mais novo ao mais antigo."""
    shorts = [
        row
        for row in _load_videos(storage).values()
        if row.get("format") == "short" and row.get("title")
    ]
    shorts.sort(key=lambda row: str(row.get("published_at") or ""), reverse=True)
    return [" ".join(_HASHTAG_TITULO.sub("", str(row["title"])).split()) for row in shorts[:limite]]


def text_variants(
    storage: Path,
    *,
    evento: str | None,
    descricao: str | None,
    tipo: str = "titulo_short",
    cenario: str | None = None,
) -> dict:
    """`variar texto`: variações humanas de título de Short, letreiro de capa ou legenda de Reel.

    Só leitura: não grava nada e não fala com YouTube nem Instagram. Sem provedor de
    texto (ou se ele falhar), a frase sai do banco de reserva e o status é ``BANCO``.
    """
    from src.application.services import natural_text
    from src.application.services.channel_profile import ChannelProfileError

    if not evento or not descricao or not descricao.strip():
        raise DailySessionError("Informe --evento e --descricao em `variar texto`.")
    evento = evento.upper()
    if evento not in natural_text.HUMAN_BANK:
        raise DailySessionError(
            "Use --evento com um de: " + ", ".join(sorted(natural_text.HUMAN_BANK)) + "."
        )
    if tipo not in natural_text.KINDS:
        raise DailySessionError("Use --tipo com titulo_short, capa ou legenda_reel.")
    try:
        game: str | None = load_channel_profile().game
    except ChannelProfileError:
        game = None
    moment = {
        "event": evento,
        "descricao": descricao.strip(),
        "transcricao": "",
        "cenario": (cenario or "").strip(),
    }
    avoid = _recent_short_titles(storage)

    async def go() -> dict:
        try:
            llm = await TEXT_VARIANTS_LLM_FACTORY()
        except Exception:  # sem IA cai no banco; a mensagem do provedor não sai daqui
            llm = None
        if tipo == "legenda_reel":
            return await natural_text.reel_caption(llm, moment=moment, game=game, avoid=avoid)
        return await natural_text.short_variants(
            llm, moment=moment, game=game, avoid=avoid, kind=tipo
        )

    resultado = asyncio.run(go())
    return {
        "status": "OK" if resultado["fonte"] == "llm" else "BANCO",
        "tipo": tipo,
        "escolhido": resultado["escolhido"],
        "alternativas": resultado["alternativas"],
        "fonte": resultado["fonte"],
        "descartadas": resultado["descartadas"],
        "aviso": (
            "Confira com o trecho antes de usar: o texto só vale se o vídeo mostrar o que ele diz "
            "(quem estava perto, o que aconteceu depois). Na dúvida, prefira a reação ou a pergunta."
        ),
    }


def _seo_candidates(storage: Path) -> dict:
    from src.application.services.seo_candidates import seo_candidates

    return seo_candidates(_learning_dir(storage), now=_now(), hold=_hold_ids(storage))


# --- reach (spec 018, alcance e CTR por vídeo) --------------------------------------

REACH_DONE_FILE = "reach_reports_done.json"


async def _reporting_client():
    """Cliente da YouTube Reporting API com a conta do dono (só leitura de relatórios)."""
    from src.infrastructure.youtube.youtube_reporting_client import YouTubeReportingClient
    from src.interfaces.cli.daily_commands import _read_client

    client = await _read_client()
    return YouTubeReportingClient(client.credentials)


# Tests replace this; the suite never reaches the Reporting API.
REPORTING_CLIENT_FACTORY: Callable[[], Awaitable[Any]] = _reporting_client


def _reach_done(path: Path) -> set[str]:
    try:
        return {str(v) for v in json.loads(path.read_text(encoding="utf-8")).get("ids", [])}
    except (OSError, ValueError, AttributeError):
        return set()


def reach_measure(storage: Path) -> dict:
    """`medir alcance`: lê o relatório de alcance do canal e grava no ledger local (só leitura).

    Cria o job da Reporting API uma única vez e baixa só os relatórios que ainda não foram
    processados (ids em learning/reach_reports_done.json). API desativada não levanta: volta
    o link para ativar.
    """
    from src.application.services.learning.ledger_store import write_json_atomic
    from src.application.services.learning.reach import parse_reach_csv, record_reach
    from src.infrastructure.youtube.youtube_reporting_client import ReportingApiDisabled

    learning = _learning_dir(Path(storage))
    done_path = learning / REACH_DONE_FILE
    done = _reach_done(done_path)

    async def go() -> dict:
        client = await REPORTING_CLIENT_FACTORY()
        job_id = await client.ensure_job()
        reports = await client.list_reports(job_id)
        novos = [r for r in reports if r.get("id") and str(r["id"]) not in done]
        gravadas = 0
        for report in novos:
            text = await client.download(report)
            gravadas += record_reach(parse_reach_csv(text), base_dir=learning)
            done.add(str(report["id"]))
            learning.mkdir(parents=True, exist_ok=True)
            write_json_atomic(done_path, {"ids": sorted(done)})
        return {
            "job_id": job_id,
            "total": len(reports),
            "novos": len(novos),
            "gravadas": gravadas,
        }

    try:
        result = asyncio.run(go())
    except ReportingApiDisabled as exc:
        return {
            "status": "API_DESATIVADA",
            "job_id": None,
            "relatorios_novos": 0,
            "observacoes": [str(exc)],
            "ativar": exc.activation_url,
        }
    if result["total"] == 0:
        return {
            "status": "SEM_RELATORIOS",
            "job_id": result["job_id"],
            "relatorios_novos": 0,
            "observacoes": [
                "O YouTube ainda não gerou relatórios de alcance para este canal; "
                "o primeiro costuma levar até dois dias."
            ],
            "ativar": None,
        }
    return {
        "status": "OK",
        "job_id": result["job_id"],
        "relatorios_novos": result["novos"],
        "observacoes": [
            f"{result['gravadas']} observações novas de alcance e CTR gravadas "
            f"({result['novos']} relatório(s) novo(s) de {result['total']})."
        ],
        "ativar": None,
    }


# --- diagnóstico das IAs (`diagnosticar ia`: só leitura) --------------------------

AI_DIAGNOSE_TIMEOUT_SECONDS = 90
AI_DIAGNOSE_PROMPT = "Responda apenas OK."
_SECRET_LIKE = re.compile(
    r"sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{8,}|Bearer\s+\S+|[A-Za-z0-9_\-]{24,}"
)


async def _ai_registry():
    from src.infrastructure.ai.registry import ProviderRegistry
    from src.infrastructure.secrets import get_secret_provider

    return ProviderRegistry(get_secret_provider())


AI_DIAGNOSE_REGISTRY_FACTORY: Callable[[], Awaitable[Any]] = _ai_registry


def _mask_motivo(exc: BaseException) -> str:
    """Nome da exceção + 160 primeiros caracteres da mensagem, sem nada que pareça chave."""
    message = _SECRET_LIKE.sub("…", str(exc)).strip()[:160]
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


async def _probe_text(provider: Any) -> dict:
    name = str(getattr(provider, "name", "?"))
    started = time.perf_counter()
    try:
        await asyncio.wait_for(
            provider.generate(AI_DIAGNOSE_PROMPT, metadata={"max_tokens": 16}),
            timeout=AI_DIAGNOSE_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # diagnóstico: qualquer falha vira FALHOU com motivo mascarado
        status, motivo = "FALHOU", _mask_motivo(exc)
    else:
        status, motivo = "OK", "respondeu"
    return {
        "provider": name,
        "status": status,
        "motivo": motivo,
        "segundos": round(time.perf_counter() - started, 2),
    }


async def _diagnose_text(registry: Any) -> list[dict]:
    from src.infrastructure.ai.registry import (
        _KEYLESS_TEXT_PROVIDERS,
        _TEXT_PROVIDER_CLASSES,
        DEFAULT_TEXT_PROVIDERS,
        _parse_provider_names,
    )

    env = getattr(registry, "env", os.environ)
    names = _parse_provider_names(env.get("AI_TEXT_PROVIDERS", DEFAULT_TEXT_PROVIDERS))
    returned = {str(getattr(p, "name", "?")): p for p in await registry.text_providers()}

    slots: list[dict | Awaitable[dict]] = []
    for name in names:
        if name in returned:
            slots.append(_probe_text(returned[name]))
        elif name in _KEYLESS_TEXT_PROVIDERS:
            slots.append(
                {
                    "provider": name,
                    "status": "FORA_DO_AR",
                    "motivo": "CLI indisponível (binário ausente ou sem login)",
                    "segundos": 0.0,
                }
            )
        elif name in _TEXT_PROVIDER_CLASSES:
            slots.append(
                {
                    "provider": name,
                    "status": "SEM_CHAVE",
                    "motivo": "chave não cadastrada no cofre de segredos",
                    "segundos": 0.0,
                }
            )
        else:
            slots.append(
                {
                    "provider": name,
                    "status": "FALHOU",
                    "motivo": "provider desconhecido em AI_TEXT_PROVIDERS",
                    "segundos": 0.0,
                }
            )
    pending = [slot for slot in slots if not isinstance(slot, dict)]
    probed = iter(await asyncio.gather(*pending))
    return [slot if isinstance(slot, dict) else next(probed) for slot in slots]


async def _diagnose_image(registry: Any) -> list[dict]:
    from src.infrastructure.ai.registry import (
        _IMAGE_PROVIDER_CLASSES,
        _KEYLESS_IMAGE_PROVIDERS,
        DEFAULT_IMAGE_PROVIDERS,
        _parse_provider_names,
    )

    env = getattr(registry, "env", os.environ)
    names = _parse_provider_names(env.get("THUMBNAIL_IMAGE_PROVIDERS", DEFAULT_IMAGE_PROVIDERS))
    # O registry só devolve os de imagem disponíveis (chave presente ou Codex com login);
    # nenhum deles gera imagem aqui.
    available = {str(getattr(p, "name", "?")) for p in await registry.image_providers()}
    rows: list[dict] = []
    for name in names:
        if name in available:
            rows.append({"provider": name, "status": "DISPONIVEL"})
        elif name in _KEYLESS_IMAGE_PROVIDERS:
            rows.append({"provider": name, "status": "FORA_DO_AR"})
        elif name in _IMAGE_PROVIDER_CLASSES:
            rows.append({"provider": name, "status": "SEM_CHAVE"})
    return rows


AI_DIAGNOSE_KEY_NAMES = ("anthropic_api_key", "openai_api_key", "gemini_api_key")
CODEX_PLAN_WARN_DAYS = 3


async def _diagnose_keys(registry: Any) -> list[dict]:
    """Confere o formato das chaves de IA no cofre. Nunca devolve nem registra o valor."""
    from src.infrastructure.ai.registry import key_looks_complete

    provider = getattr(registry, "secret_provider", None)
    if provider is None:
        return []
    rows: list[dict] = []
    for name in AI_DIAGNOSE_KEY_NAMES:
        try:
            if not await provider.exists(name):
                rows.append({"nome": name, "status": "SEM_CHAVE"})
                continue
            value = str(await provider.get(name) or "")
        except Exception as exc:  # diagnóstico: falha do cofre vira linha, não derruba
            rows.append({"nome": name, "status": "FALHOU", "motivo": _mask_motivo(exc)})
            continue
        if key_looks_complete(name, value):
            rows.append({"nome": name, "status": "OK"})
        else:
            rows.append(
                {
                    "nome": name,
                    "status": "CHAVE_TRUNCADA",
                    "tamanho": len(value),
                    "prefixo": value[:6],
                }
            )
    return rows


def _plano_codex(hoje: date) -> dict | None:
    """Aviso do fim do ChatGPT Plus a partir de ``CODEX_PLAN_ENDS`` (AAAA-MM-DD).

    Sem a variável, ou com data inválida, não há plano para avisar (devolve None).
    """
    raw = os.environ.get("CODEX_PLAN_ENDS", "").strip()
    if not raw:
        return None
    try:
        fim = date.fromisoformat(raw)
    except ValueError:
        return None
    dias = (fim - hoje).days
    if dias < 0:
        aviso: str | None = (
            f"VENCIDO: o ChatGPT Plus venceu em {fim.isoformat()}; o Codex parou: "
            "texto cai para claude-cli e gemini, capas voltam para a caixa do Gemini"
        )
    elif dias <= CODEX_PLAN_WARN_DAYS:
        aviso = (
            f"o ChatGPT Plus vence em {dias} dias; depois disso o Codex para: "
            "texto cai para claude-cli e gemini, capas voltam para a caixa do Gemini"
        )
    else:
        aviso = None
    return {"vence_em_dias": dias, "aviso": aviso}


def _ai_extras(result: dict, chaves: list[dict], plano: dict | None) -> dict:
    """Acrescenta ``chaves`` e ``plano_codex`` e cita chave cortada e aviso no ``resumo``."""
    result["chaves"] = chaves
    notas: list[str] = []
    for row in chaves:
        if row["status"] == "CHAVE_TRUNCADA":
            notas.append(
                f"CHAVE_TRUNCADA: {row['nome']} tem {row['tamanho']} caracteres "
                f"(começa com {row['prefixo']!r})."
            )
    if plano is not None:
        result["plano_codex"] = plano
        if plano["aviso"]:
            notas.append(plano["aviso"].rstrip(".") + ".")
    if notas:
        result["resumo"] = result["resumo"] + " " + " ".join(notas)
    return result


def _ai_health_result(texto: list[dict], imagem: list[dict]) -> dict:
    oks = [row for row in texto if row["status"] == "OK"]
    ruins = [row for row in texto if row["status"] != "OK"]
    if not oks:
        status = "FALHOU"
    elif ruins:
        status = "ATENCAO"
    else:
        status = "OK"
    if not texto:
        texto_resumo = "nenhum provider de texto configurado"
    else:
        texto_resumo = f"texto {len(oks)} de {len(texto)} OK"
        if ruins:
            texto_resumo += " (" + ", ".join(f"{r['provider']} {r['status']}" for r in ruins) + ")"
    disponiveis = sum(1 for row in imagem if row["status"] == "DISPONIVEL")
    imagem_resumo = f"imagem {disponiveis} de {len(imagem)} disponível(is)"
    return {
        "status": status,
        "texto": texto,
        "imagem": imagem,
        "resumo": f"{status}: {texto_resumo}; {imagem_resumo}.",
    }


def ai_diagnose(storage: Path, *, agora: datetime | None = None) -> dict:
    """`diagnosticar ia`: manda "Responda apenas OK." a cada provider de texto e checa os de imagem.

    Só leitura: não gera imagem, não chama API de chave e não escreve no YouTube. Confere o
    formato das chaves no cofre (``chaves``) e o prazo do ChatGPT Plus (``plano_codex``, a partir
    de ``CODEX_PLAN_ENDS``). ``agora`` existe para os testes; por padrão é a hora de Brasília.
    Grava o resultado em ``improvement/health/AAAA-MM-DD-ia.json`` (sem valores de chave).
    """
    from src.application.services.learning.ledger_store import write_json_atomic

    now = agora or _now()

    async def go() -> tuple[list[dict], list[dict], list[dict]]:
        registry = await AI_DIAGNOSE_REGISTRY_FACTORY()
        texto = await _diagnose_text(registry)
        imagem = await _diagnose_image(registry)
        chaves = await _diagnose_keys(registry)
        return texto, imagem, chaves

    plano = _plano_codex(now.date())
    try:
        texto, imagem, chaves = asyncio.run(go())
    except Exception as exc:  # o registry nem montou: nada foi testado
        result = {
            "status": "FALHOU",
            "texto": [],
            "imagem": [],
            "resumo": f"FALHOU: não foi possível montar os providers de IA ({_mask_motivo(exc)}).",
        }
        chaves = []
    else:
        result = _ai_health_result(texto, imagem)
    result = _ai_extras(result, chaves, plano)

    health = storage / "improvement" / "health"
    health.mkdir(parents=True, exist_ok=True)
    write_json_atomic(
        health / f"{now.date().isoformat()}-ia.json",
        {"gerado_em": now.isoformat(timespec="seconds"), **result},
    )
    return result


# --- standing order ---------------------------------------------------------------


def _standing(storage: Path) -> StandingOrderStore:
    from src.application.services.standing_order import StandingOrderStore

    return StandingOrderStore(base=storage / "authority" / "standing")


def standing_authorize(storage: Path, *, confirm_limits: bool) -> dict:
    """`autorizar melhoria contínua`: the owner records the standing order (limits + validity)."""
    from src.application.services.standing_order import (
        DEFAULT_LIMITS,
        DEFAULT_SCOPE,
        SHADOW_DAYS,
        VALID_DAYS,
    )

    summary = (
        f"Escopo: {', '.join(DEFAULT_SCOPE)}. Validade: {VALID_DAYS} dias. "
        f"Modo sombra nos primeiros {SHADOW_DAYS} dias (só prepara e relata).\n"
        + "\n".join(f"  - {key}: {value}" for key, value in DEFAULT_LIMITS.items())
        + "\nFora do escopo: visibilidade, exclusão, comentários, banner, trailer, seções, Reel já publicado."
    )
    click.echo(summary, err=True)
    if not confirm_limits:
        if not sys.stdin.isatty():
            raise DailySessionError(
                "Sem terminal interativo. Releia os limites acima e, se o dono concorda, "
                "rode de novo com --confirmo-limites."
            )
        if not click.confirm(
            "Gravar a ordem permanente com estes limites?", default=False, err=True
        ):
            return {"status": "CANCELADA"}
    order = _standing(storage).authorize()
    return {
        "status": "AUTORIZADA",
        "id": order["id"],
        "valid_until": order["valid_until"],
        "shadow_until": order["shadow_until"],
        "limits": order["limits"],
    }


def standing_pause(storage: Path) -> dict:
    store = _standing(storage)
    if store.active() is None:
        return {"status": "SEM_ORDEM_ATIVA", "motivo": getattr(store, "last_problem", None)}
    store.pause("pausada pelo dono")
    return {"status": "PAUSADA"}


# --- daily routine ----------------------------------------------------------------


def _hold_ids(storage: Path) -> set[str]:
    """Videos the owner marked as untouchable (e.g. running a Studio "Test & compare")."""
    path = _inventory(storage) / "hold.json"
    try:
        return {str(v) for v in json.loads(path.read_text(encoding="utf-8")).get("video_ids", [])}
    except (OSError, ValueError, AttributeError):
        return set()


def _age_days(video: dict | None) -> int | None:
    published = (video or {}).get("published_at")
    if not published:
        return None
    try:
        moment = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, (_now() - moment.astimezone(SAO_PAULO)).days)


def improve(
    storage: Path,
    channel: str,
    *,
    shadow: bool,
    read_client: Callable,
    publication: Callable,
    measure: Callable[[Path, str], dict],
) -> dict:
    """`melhorar o canal`: measure, audit, prepare covers and (under the standing order) apply."""
    standing = _standing(storage)
    active = standing.active()
    shadow_mode = shadow or active is None or standing.is_shadow()
    report: dict[str, Any] = {
        "date": _now().date().isoformat(),
        "modo": "SOMBRA" if shadow_mode else "APLICAR",
        "ordem_permanente": (active or {}).get("id"),
        "motivo_sombra": None,
    }
    if shadow_mode:
        report["motivo_sombra"] = (
            "pedido --sombra"
            if shadow
            else "sem ordem permanente ativa"
            if active is None
            else "primeiros dias da ordem"
        )

    steps: dict[str, dict[str, Any]] = {}

    def run_step(name: str, fn: Callable[[], dict]) -> dict:
        try:
            steps[name] = fn()
        except Exception as exc:  # a failed step never stops the routine
            steps[name] = {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
        return steps[name]

    run_step("medir", lambda: measure(storage, channel))
    run_step("alcance", lambda: reach_measure(storage))
    run_step("experimentos", lambda: close_experiments(storage))
    run_step("mercado", lambda: market_study(storage, channel))
    run_step("auditar_capas", lambda: cover_audit(storage, channel, read_client))
    limits = (active or {}).get("limits", {})
    usage = standing.usage_today() if active else {}
    room = max(
        0, int(limits.get("covers_per_day", DEFAULT_COVERS_PER_RUN)) - int(usage.get("covers", 0))
    )
    quantity = room if active and not shadow_mode else DEFAULT_COVERS_PER_RUN
    if quantity > 0:
        run_step("preparar_capas", lambda: cover_prepare(storage, channel, quantity))
    else:
        steps["preparar_capas"] = {
            "status": "TETO_DIARIO",
            "motivo": "limite de capas do dia atingido",
        }

    if shadow_mode:
        steps["aplicar_capas"] = {"status": "SOMBRA", "motivo": report["motivo_sombra"]}
    else:
        videos = _load_videos(storage)
        hold = _hold_ids(storage)

        def allow(package: dict) -> tuple[bool, str]:
            video_id = str(package.get("existing_video_id"))
            if video_id in hold:
                return False, "marcado como intocável em hold.json (teste do Studio)"
            return standing.check(
                "cover", video_id=video_id, video_age_days=_age_days(videos.get(video_id))
            )

        applied: list[tuple[dict, dict]] = []

        def on_applied(package: dict, row: dict) -> None:
            standing.record_use("cover", video_id=row["video_id"])
            applied.append((package, row))

        run_step(
            "aplicar_capas",
            lambda: apply_prepared_covers(storage, publication, allow=allow, on_applied=on_applied),
        )
        run_step("abrir_experimentos", lambda: open_cover_experiments(storage, applied))

    run_step("seo_candidatos", lambda: _seo_candidates(storage))
    steps["metadados"] = {
        "status": "MANUAL",
        "motivo": (
            "Os candidatos de SEO saem em `seo_candidatos`. Título, descrição e tags exigem o conteúdo "
            "real do vídeo: `preparar otimização do vídeo <id>` (local) e, depois da revisão, "
            "`aplicar otimização do vídeo <id>` (escrita, só com a ordem do dono)."
        ),
    }
    report["passos"] = steps
    report["relatorio"] = str(_write_report(storage, report))
    return report


def _write_report(storage: Path, report: dict) -> Path:
    directory = storage / "improvement" / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{report['date']}.md"
    lines = [
        f"# Melhoria contínua · {report['date']}",
        "",
        f"Modo: **{report['modo']}**"
        + (f" ({report['motivo_sombra']})" if report.get("motivo_sombra") else "")
        + (
            f" · ordem permanente `{report['ordem_permanente']}`"
            if report.get("ordem_permanente")
            else ""
        ),
        "",
    ]
    for name, step in report["passos"].items():
        lines.append(f"## {name}")
        lines.append("```json")
        lines.append(json.dumps(step, ensure_ascii=False, indent=2, default=str))
        lines.append("```")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# --- entry point ------------------------------------------------------------------


def run(
    action: str,
    *,
    store: Any,
    storage: Path,
    channel: str,
    quantity: int | None,
    shadow: bool,
    read_client: Callable,
    publication: Callable,
    confirm_limits: bool = False,
    video_id: str | None = None,
    video_ids: list[str] | None = None,
    style: str | None = None,
    evento: str | None = None,
    descricao: str | None = None,
    tipo_texto: str | None = None,
    cenario: str | None = None,
) -> dict:
    if os.getenv("STORAGE_PATH") is None and not storage.exists():
        storage.mkdir(parents=True, exist_ok=True)
    if action == "text_variants":
        return text_variants(
            storage,
            evento=evento,
            descricao=descricao,
            tipo=tipo_texto or "titulo_short",
            cenario=cenario,
        )
    if action == "cover_undo":
        return cover_undo(storage, str(video_id or ""), publication)
    if action == "reach_measure":
        return reach_measure(storage)
    if action == "ai_diagnose":
        return ai_diagnose(storage)
    if action == "cover_audit":
        return cover_audit(storage, channel, read_client)
    if action == "cover_prepare":
        return cover_prepare(storage, channel, quantity, video_ids=video_ids, style=style)
    if action == "cover_receive":
        return cover_receive(storage, channel)
    if action == "cover_apply":
        applied: list[tuple[dict, dict]] = []
        result = apply_prepared_covers(
            storage, publication, on_applied=lambda package, row: applied.append((package, row))
        )
        if applied:
            result["experimentos"] = open_cover_experiments(storage, applied)
        return result
    if action == "market_study":
        return market_study(storage, channel)
    if action == "vidiq_study":
        return vidiq_study(storage)
    if action == "standing_authorize":
        return standing_authorize(storage, confirm_limits=confirm_limits)
    if action == "standing_pause":
        return standing_pause(storage)
    if action == "improve":
        from src.interfaces.cli.daily_commands import _measure

        return improve(
            storage,
            channel,
            shadow=shadow,
            read_client=read_client,
            publication=publication,
            measure=_measure,
        )
    raise DailySessionError(f"Ordem de melhoria não reconhecida: {action}")
