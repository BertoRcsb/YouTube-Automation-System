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
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import click

from src.application.services.channel_profile import load_channel_profile
from src.application.services.daily_session_store import DailySessionError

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


def _refiner_for(providers: list) -> Callable[[bytes], Any]:
    """Refino da imagem do Gemini (spec 017): o Codex CLI, se estiver entre os provedores."""
    refiner = next((p for p in providers if getattr(p, "name", "") == "codex"), None)
    extra = _nvg_instructions()

    async def refine(image_bytes: bytes, protect: list | None = None) -> Any:
        from src.application.services.image_refine import refine_image

        return await refine_image(
            image_bytes, refiner=refiner, extra_instructions=extra, protect=protect
        )

    return refine


def cover_prepare(storage: Path, channel: str, quantity: int | None) -> dict:
    """`preparar capas`: local; generates new covers and READY_FOR_REVIEW packages."""
    from src.application.services.daily_cover_audit import CoverAudit
    from src.application.services.daily_cover_flow import prepare_covers

    doc = CoverAudit(path=_inventory(storage) / "covers.json").load()
    if not doc.get("videos"):
        raise DailySessionError("Nenhuma auditoria encontrada. Rode `auditar as capas` primeiro.")
    videos = _load_videos(storage)
    profile = load_channel_profile()
    providers = _image_providers()
    # Without an automatic generator the Gemini lane still works: the inbox gets the prompt and
    # the reference sheet, and `receber capas` picks up what the owner saves there.
    result = asyncio.run(
        prepare_covers(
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
        )
    )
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


def market_study(storage: Path, channel: str) -> dict:
    """`estudar o mercado`: read-only. Writes storage/market/ and only CANDIDATE patterns."""
    from src.application.services.learned_patterns import LearnedPatterns
    from src.application.services.market_study import study_market
    from src.application.services.thumb_market import study_thumbnails

    profile = load_channel_profile()
    today = _now().date()

    async def go() -> dict:
        research = await RESEARCH_COLLECTOR(channel, profile.game, profile.platform)
        return await study_market(
            research=research or {},
            game=profile.game,
            platform=profile.platform,
            today=today,
            storage=storage,
            patterns=LearnedPatterns(PATTERNS_PATH),
        )

    market = asyncio.run(go())
    try:
        data = json.loads(Path(market["path"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        data = {}

    def as_thumbs(rows: list) -> list[dict]:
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
        thumbs = {k: thumbs.get(k) for k in ("status", "n", "diferencas", "arquivo") if k in thumbs}
    except Exception as exc:  # the cover study never blocks the title/tag study
        thumbs = {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
    return {"status": market.get("status"), "mercado": market, "capas": thumbs}


def _seo_candidates(storage: Path) -> dict:
    from src.application.services.seo_candidates import seo_candidates

    return seo_candidates(_learning_dir(storage), now=_now(), hold=_hold_ids(storage))


# --- standing order ---------------------------------------------------------------


def _standing(storage: Path):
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

    steps: dict[str, Any] = {}

    def run_step(name: str, fn: Callable[[], dict]) -> dict:
        try:
            steps[name] = fn()
        except Exception as exc:  # a failed step never stops the routine
            steps[name] = {"status": "FALHOU", "motivo": f"{type(exc).__name__}: {str(exc)[:200]}"}
        return steps[name]

    run_step("medir", lambda: measure(storage, channel))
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
) -> dict:
    if os.getenv("STORAGE_PATH") is None and not storage.exists():
        storage.mkdir(parents=True, exist_ok=True)
    if action == "cover_audit":
        return cover_audit(storage, channel, read_client)
    if action == "cover_prepare":
        return cover_prepare(storage, channel, quantity)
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
