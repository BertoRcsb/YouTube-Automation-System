"""Ordem `estudar o vidiq`: a parte paga do estudo, dentro de um teto (spec 018, T26a).

Só leitura no canal: as chamadas pesquisam o mercado (capas, YouTube, Reels e Shorts) e
cada uma custa 5 créditos. Regras:

- teto da ordem de 300 créditos no total (``TETO_CREDITOS``), aplicado pelo guard;
- o ``CreditLedger`` persistente (70/dia, 2.000/mês) também manda: se recusar, para;
- ``vidiq_balance`` é grátis e roda antes e depois; se o saldo não cobre a próxima
  chamada, o estudo para e relata o que já fez;
- cache de 24 h por ferramenta e argumentos: hit não gasta crédito;
- "Not enough credits" na resposta conta como sem crédito (não gasta e para);
- o arquivo ``storage/market/vidiq-AAAA-MM-DD.json`` guarda só destaques (no máximo 40
  itens ou linhas por chamada), nunca a resposta bruta.

Este módulo não cria cliente nem lê ambiente: quem chama injeta o cliente, o guard e o
diretório. Assim os testes usam um cliente falso e nunca falam com o vidIQ.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from src.application.services.learning.ledger_store import write_json_atomic
from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditGuardError
from src.infrastructure.vidiq.research_cache import VidIQResearchCache

CUSTO_CHAMADA = 5.0
TETO_CREDITOS = 300.0
CACHE_TTL_HOURS = 24
DESTAQUES_MAX = 40
DIAS_RECENTES = 90
BALANCE_TOOL = "vidiq_balance"
ORDEM_DESLIGADA = "SEM_CREDITO_OU_DESLIGADO"
SEM_CREDITO = "SEM_CREDITO"
NOT_ENOUGH = "Not enough credits"

# Capas do estilo do estudo (spec 018): as cinco capas novas.
VIDEOS_CAPA = (
    "1G5IxQvr4qY",
    "AXZVU7RdySw",
    "Oz2FOZu9dDE",
    "5eHz6PjGxaA",
    "sg1wxADzIPA",
)
TEMAS = ("arma reforger", "gran turismo 7")
PALAVRAS_PESQUISA = ("arma reforger ps5", "gran turismo 7", "arma reforger brasil")
BUSCAS_REELS = (
    ("arma reforger gameplay", "jogadores de milsim e de tiro tático"),
    ("gran turismo 7", "jogadores de corrida no PlayStation"),
)

_SALDO_KEYS = ("balance", "credits", "creditBalance", "remainingCredits", "remaining", "available")
_LISTA_KEYS = ("items", "results", "videos", "outliers", "keywords", "thumbnails", "data", "rows")
_CAMPOS = {
    "titulo": ("title", "videoTitle", "name", "keyword", "query"),
    "canal": ("channelTitle", "channelName", "channel", "author"),
    "views": ("views", "viewCount", "viewsCount"),
    "razao": ("outlierScore", "outlier_score", "outlierRatio", "ratio", "score", "searchVolume"),
    "id": ("videoId", "video_id", "id"),
}


def _item(ferramenta: str, argumentos: dict[str, Any], grupo: str) -> dict[str, Any]:
    return {"ferramenta": ferramenta, "argumentos": argumentos, "grupo": grupo}


def plano_chamadas(hoje: date) -> list[dict[str, Any]]:
    """Chamadas da ordem, em ordem de prioridade (capas, YouTube, Reels e Shorts)."""
    desde = (hoje - timedelta(days=DIAS_RECENTES)).isoformat()
    plano: list[dict[str, Any]] = []
    for tema in TEMAS:
        for mudanca in ("thumbnail", "both"):
            plano.append(
                _item(
                    "vidiq_title_thumbnail_wins",
                    {"summary": tema, "changeType": mudanca, "publishedWithin": "3_months"},
                    "capas",
                )
            )
    for video_id in VIDEOS_CAPA:
        plano.append(_item("vidiq_score_thumbnail", {"videoId": video_id}, "capas"))
    for tema in TEMAS:
        for tipo in ("long", "short"):
            plano.append(_item("vidiq_outliers", {"keyword": tema, "contentType": tipo}, "youtube"))
    for tema in TEMAS:
        for formato in ("long", "short"):
            plano.append(
                _item(
                    "vidiq_trending_videos",
                    {"videoFormat": formato, "titleQuery": tema},
                    "youtube",
                )
            )
    for palavra in PALAVRAS_PESQUISA:
        plano.append(
            _item(
                "vidiq_keyword_research",
                {"mode": "research", "keyword": palavra},
                "youtube",
            )
        )
    for query, audiencia in BUSCAS_REELS:
        plano.append(
            _item(
                "vidiq_instagram_tiktok_outlier_search",
                {"query": query, "audienceQuery": audiencia, "datePostedAfter": desde},
                "reels",
            )
        )
    return plano


def resultado_desligado() -> dict[str, Any]:
    """Sem VIDIQ_CREDITS=1: devolve o status sem erro e sem tocar no vidIQ."""
    return {
        "status": ORDEM_DESLIGADA,
        "motivo": "vidIQ desligado: falta VIDIQ_CREDITS=1",
        "creditos_gastos": 0.0,
        "saldo_antes": None,
        "saldo_depois": None,
        "chamadas": [],
        "arquivo": None,
    }


def _numero(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"\d+(?:\.\d+)?", value.strip()):
        return float(value.strip())
    return None


def saldo_de(parsed: Any) -> float | None:
    """Saldo em créditos da resposta do ``vidiq_balance``; None quando não há número."""
    data = getattr(parsed, "data", None)
    if isinstance(data, dict):
        for key in _SALDO_KEYS:
            value = _numero(data.get(key))
            if value is not None:
                return value
    text = getattr(parsed, "text", None) or ""
    match = re.search(r"(?i)(?:saldo|balance|credits?|créditos?)\D{0,20}(\d+)", text)
    return float(match.group(1)) if match else None


def _sem_credito(parsed: Any) -> bool:
    try:
        texto = json.dumps(
            {"data": getattr(parsed, "data", None), "text": getattr(parsed, "text", None)},
            ensure_ascii=False,
            default=str,
        )
    except (TypeError, ValueError):
        return False
    return NOT_ENOUGH.lower() in texto.lower()


def _seguro(value: Any) -> Any:
    if isinstance(value, str):
        return value[:200]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None


def _itens(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in _LISTA_KEYS:
            value = data.get(key)
            if isinstance(value, list):
                return value
        for value in data.values():
            if isinstance(value, list):
                return value
    return []


def destaques_de(parsed: Any) -> list[dict[str, Any]]:
    """Até 40 destaques: título, canal, views, razão ou nota e id quando existirem.

    Sem lista estruturada, usa as primeiras 40 linhas do texto, cortadas em 200 caracteres.
    """
    itens = [item for item in _itens(getattr(parsed, "data", None)) if isinstance(item, dict)]
    if itens:
        destaques = []
        for item in itens[:DESTAQUES_MAX]:
            linha: dict[str, Any] = {}
            for campo, chaves in _CAMPOS.items():
                for chave in chaves:
                    valor = _seguro(item.get(chave))
                    if valor is not None:
                        linha[campo] = valor
                        break
            destaques.append(linha)
        return destaques
    texto = getattr(parsed, "text", None) or ""
    linhas = [linha.strip()[:200] for linha in texto.splitlines() if linha.strip()]
    return [{"linha": linha} for linha in linhas[:DESTAQUES_MAX]]


def _registro(item: dict[str, Any], status: str, creditos: float, **extra: Any) -> dict[str, Any]:
    return {
        "ferramenta": item["ferramenta"],
        "argumentos": item["argumentos"],
        "grupo": item["grupo"],
        "status": status,
        "creditos": creditos,
        **extra,
    }


async def _saldo_atual(client: Any) -> float | None:
    try:
        return saldo_de(await client.call_tool(BALANCE_TOOL, {}))
    except Exception:  # noqa: BLE001 - saldo indisponível não derruba o estudo
        return None


async def estudar_vidiq(
    client: Any,
    *,
    storage: Path,
    hoje: date,
    guard: CreditBudgetGuard,
    cache: VidIQResearchCache | None = None,
) -> dict[str, Any]:
    """Roda o plano dentro do teto e grava storage/market/vidiq-<dia>.json.

    ``client`` é um cliente vidIQ já conectado (``call_tool(nome, argumentos)``).
    ``guard`` deve vir com ``allow_credit_usage=True``, o teto e o ledger persistente.
    """
    cache = cache or VidIQResearchCache(storage_path=str(storage), ttl_hours=CACHE_TTL_HOURS)
    plano = plano_chamadas(hoje)
    saldo_antes = await _saldo_atual(client)
    guard.initialize_run(balance=saldo_antes)

    chamadas: list[dict[str, Any]] = []
    motivo_parada: str | None = None
    nao_feitas = 0
    for indice, item in enumerate(plano):
        ferramenta, argumentos = item["ferramenta"], item["argumentos"]
        cacheado = cache.get(ferramenta, argumentos)
        if cacheado is not None:
            chamadas.append(_registro(item, "CACHE", 0.0, destaques=cacheado.get("destaques", [])))
            continue
        try:
            guard.authorize(ferramenta, CUSTO_CHAMADA)
        except CreditGuardError as exc:
            motivo_parada = f"{type(exc).__name__}: {str(exc)[:200]}"
            nao_feitas = len(plano) - indice
            break
        try:
            parsed = await client.call_tool(ferramenta, argumentos)
        except Exception as exc:  # noqa: BLE001 - erro de uma chamada não derruba as outras
            chamadas.append(_registro(item, "ERRO", 0.0, motivo=type(exc).__name__))
            continue
        if _sem_credito(parsed):
            chamadas.append(_registro(item, SEM_CREDITO, 0.0, motivo=NOT_ENOUGH))
            motivo_parada = NOT_ENOUGH
            nao_feitas = len(plano) - indice - 1
            break
        if getattr(parsed, "is_error", False):
            chamadas.append(_registro(item, "ERRO", 0.0, motivo="resposta de erro do vidIQ"))
            continue
        destaques = destaques_de(parsed)
        guard.record(ferramenta, CUSTO_CHAMADA)
        cache.put(ferramenta, argumentos, {"destaques": destaques})
        chamadas.append(_registro(item, "OK", CUSTO_CHAMADA, destaques=destaques))

    saldo_depois = await _saldo_atual(client)
    gastos = sum(float(c["creditos"]) for c in chamadas)
    erros = any(c["status"] in {"ERRO", SEM_CREDITO} for c in chamadas)
    if not any(c["status"] == "OK" for c in chamadas) and motivo_parada:
        status = "SEM_SALDO"  # nothing could run (balance or daily cap): not a partial result
    else:
        status = "PARCIAL" if (motivo_parada or erros) else "OK"
    resumo = {
        "status": status,
        "motivo_parada": motivo_parada,
        "nao_feitas": nao_feitas,
        "teto_creditos": TETO_CREDITOS,
        "creditos_gastos": gastos,
        "saldo_antes": saldo_antes,
        "saldo_depois": saldo_depois,
        "chamadas": chamadas,
    }
    arquivo = write_json_atomic(
        Path(storage) / "market" / f"vidiq-{hoje.isoformat()}.json",
        {"data": hoje.isoformat(), **resumo},
    )
    return {**resumo, "arquivo": str(arquivo)}
