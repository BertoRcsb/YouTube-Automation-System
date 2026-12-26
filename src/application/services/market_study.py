"""Estudo diário do mercado: o que mais cresce nos canais do nicho (spec 017).

Recebe o resultado já coletado por `collect_daily_research` (este módulo não faz
rede), marca os vídeos de referência com desempenho muito acima da mediana
(outliers, por views por hora) e compara a estrutura deles com o resto.

Só gera padrões CANDIDATOS no repositório de padrões aprendidos. Nada vira base
sem experimento. Regras determinísticas e explicáveis, sem modelo.
"""

import json
import math
import re
import statistics
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from src.application.services.learning.ledger_store import write_json_atomic
from src.infrastructure.vidiq.credit_guard import CreditGuardError

if TYPE_CHECKING:
    from src.application.services.learned_patterns import LearnedPatterns
    from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
MARKET_DIR = "market"
# Custo, em créditos, de cada tool do vidIQ usada pelo estudo. Cobrado por tool, não por estudo.
VIDIQ_TOOL_COSTS: dict[str, float] = {"outliers": 5.0, "trending": 5.0, "keyword_research": 5.0}
SEM_CREDITO = "SEM_CREDITO_OU_DESLIGADO"
SOURCE = "public_youtube_research"
_DIA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
MIN_HOURS = 6
MAX_OTHERS_LISTED = 40
MIN_AMOSTRA = 5  # vídeos com vph para calcular a mediana e mínimo de outliers
OUTLIER_FACTOR = 2.0  # outlier = vph >= 2x a mediana do mercado
LIFT_MIN_PP = 20.0  # diferença mínima, em pontos percentuais, para virar candidato
TAGS_MIN_PCT = 40.0  # uma tag precisa estar em pelo menos 40% dos outliers
FEATURES = (
    "titulo_com_numero",
    "titulo_com_pergunta",
    "titulo_com_pipe",
    "titulo_com_emoji",
    "titulo_caixa_alta",
    "titulo_cita_jogo_no_comeco",
)
_FRASES = {
    "titulo_com_numero": "têm número",
    "titulo_com_pergunta": "têm pergunta",
    "titulo_com_pipe": "usam | separando gancho e jogo",
    "titulo_com_emoji": "têm emoji",
    "titulo_caixa_alta": "estão em caixa alta",
    "titulo_cita_jogo_no_comeco": "citam o jogo logo no começo",
}


# ----- utilidades -----------------------------------------------------------


def _number(value: Any) -> float | None:
    """Número medido ou None. Ausente nunca vira zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def _norm(text: Any) -> str:
    base = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in base if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().replace("_", " ").replace("-", " ").split())


def _is_emoji(ch: str) -> bool:
    return ord(ch) > 127 and ch not in "©®°" and unicodedata.category(ch) == "So"


def _pct(count: int, total: int) -> float:
    return round(100.0 * count / total, 1) if total else 0.0


def _title_features(title: str, game: str) -> dict[str, bool]:
    letters = [ch for ch in title if ch.isalpha()]
    caps = bool(letters) and sum(ch.isupper() for ch in letters) / len(letters) >= 0.5
    game_norm = _norm(game)
    return {
        "titulo_com_numero": bool(re.search(r"\d", title)),
        "titulo_com_pergunta": "?" in title,
        "titulo_com_pipe": "|" in title,
        "titulo_com_emoji": any(_is_emoji(ch) for ch in title),
        "titulo_caixa_alta": caps,
        # "no começo" = o nome do jogo aparece nos primeiros 30 caracteres do título.
        "titulo_cita_jogo_no_comeco": bool(game_norm) and game_norm in _norm(title)[:30],
    }


def _hour(published_at: Any) -> int | None:
    parsed = _parse_dt(published_at)
    return parsed.astimezone(SAO_PAULO).hour if parsed else None


# ----- referências ----------------------------------------------------------


def _references(research: dict, game: str) -> list[dict]:
    """Vídeos de referência BR e internacionais, sem o próprio canal e sem repetição."""
    own_channel = str(research.get("channel_id") or "")
    seen: set[str] = set()
    refs: list[dict] = []
    for key in ("brazilian_references", "international_references"):
        for item in research.get(key) or []:
            if not isinstance(item, dict):
                continue
            video_id = str(item.get("video_id") or "").strip()
            title = str(item.get("title") or "").strip()
            if not video_id or not title or video_id in seen:
                continue
            if own_channel and str(item.get("channel_id") or "") == own_channel:
                continue
            seen.add(video_id)
            raw_metrics = item.get("metrics")
            metrics = raw_metrics if isinstance(raw_metrics, dict) else {}
            duration = _number(metrics.get("duration_seconds"))
            tags_raw = item.get("tags")
            tags = (
                [t.strip() for t in tags_raw if isinstance(t, str) and t.strip()]
                if isinstance(tags_raw, list)
                else None  # research sem tags: ausente, não lista vazia
            )
            evidence = item.get("format_evidence")
            fmt = evidence.get("format") if isinstance(evidence, dict) else None
            refs.append(
                {
                    "video_id": video_id,
                    "title": title,
                    "canal": item.get("channel_title") or item.get("channel"),
                    "url": item.get("url") or f"https://www.youtube.com/watch?v={video_id}",
                    "published_at": item.get("published_at"),
                    "views": _number(metrics.get("views")),
                    "duration_seconds": duration if duration and duration > 0 else None,
                    "tags": tags,
                    "formato": fmt or "unclassified",
                    "features": _title_features(title, game),
                }
            )
    return refs


def _vph(ref: dict, reference_time: datetime) -> float | None:
    published = _parse_dt(ref["published_at"])
    views = _number(ref.get("views"))
    if views is None or published is None:
        return None
    hours = (reference_time - published).total_seconds() / 3600
    if hours < MIN_HOURS:  # few hours old: views/hour is noise, never an outlier
        return None
    return views / hours


# ----- perfis e candidatos --------------------------------------------------


def _tag_shares(rows: list[dict]) -> dict[str, float]:
    tagged = [r for r in rows if r["tags"] is not None]
    if not tagged:
        return {}
    counts: Counter[str] = Counter()
    for row in tagged:
        counts.update({tag.casefold() for tag in row["tags"]})
    return {tag: _pct(count, len(tagged)) for tag, count in counts.items()}


def _dominant_format(rows: list[dict]) -> str:
    counts = Counter(r["formato"] for r in rows if r["formato"] != "unclassified")
    return counts.most_common(1)[0][0] if counts else "unclassified"


def _profile(rows: list[dict]) -> dict[str, Any]:
    n = len(rows)
    profile: dict[str, Any] = {"n": n}
    if not n:
        return profile
    profile["titulo_comprimento_medio"] = round(statistics.fmean(len(r["title"]) for r in rows), 1)
    for key in FEATURES:
        profile[key] = _pct(sum(r["features"][key] for r in rows), n)
    tag_shares = _tag_shares(rows)
    profile["tags_disponiveis"] = sum(r["tags"] is not None for r in rows)
    top_tags = sorted(tag_shares.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    profile["tags_frequentes"] = dict(top_tags) if top_tags else None
    durations = [r["duration_seconds"] for r in rows if r["duration_seconds"] is not None]
    profile["duracao_mediana_s"] = round(statistics.median(durations), 1) if durations else None
    by_format: dict[str, list[float]] = {}
    for r in rows:
        if r["duration_seconds"] is not None:
            by_format.setdefault(r["formato"], []).append(r["duration_seconds"])
    profile["duracao_mediana_s_por_formato"] = {
        fmt: round(statistics.median(values), 1) for fmt, values in sorted(by_format.items())
    } or None
    hours = [h for h in (_hour(r["published_at"]) for r in rows) if h is not None]
    if hours:
        hour, count = Counter(hours).most_common(1)[0]
        profile["horario_mais_comum"] = {"hora": hour, "pct": _pct(count, len(hours))}
    else:
        profile["horario_mais_comum"] = None
    return profile


def _plan_candidates(
    outliers: list[dict], others: list[dict], game: str, today: date
) -> list[tuple[str, str, dict, dict, dict]]:
    """Lista de (id, kind, scope, rule, evidence) com diferença grande e amostra suficiente."""
    plans: list[tuple[str, str, dict, dict, dict]] = []
    if len(outliers) < MIN_AMOSTRA or not others:
        return plans
    scope = {"game": game, "format": _dominant_format(outliers)}
    base = {"n_outliers": len(outliers), "date": today.isoformat(), "source": SOURCE}

    for key in FEATURES:
        pct_out = _pct(sum(r["features"][key] for r in outliers), len(outliers))
        pct_rest = _pct(sum(r["features"][key] for r in others), len(others))
        lift = pct_out - pct_rest
        if lift >= LIFT_MIN_PP:
            rule = {"feature": key, "pct_outliers": pct_out, "pct_demais": pct_rest}
            plans.append((f"mercado:{key}", "title", scope, rule, {**base, "lift_pp": lift}))

    tagged_out = [r for r in outliers if r["tags"] is not None]
    if len(tagged_out) >= MIN_AMOSTRA:
        share_out = _tag_shares(outliers)
        share_rest = _tag_shares(others)
        picked = []
        for tag, pct_out in share_out.items():
            pct_rest = share_rest.get(tag, 0.0)
            if pct_out >= TAGS_MIN_PCT and pct_out - pct_rest >= LIFT_MIN_PP:
                picked.append((pct_out - pct_rest, tag, pct_out, pct_rest))
        if picked:
            picked.sort(key=lambda item: (-item[0], item[1]))
            rule = {
                "tags": [
                    {"tag": tag, "pct_outliers": po, "pct_demais": pr}
                    for _, tag, po, pr in picked[:10]
                ]
            }
            plans.append(("mercado:tags", "tags", scope, rule, {**base, "lift_pp": picked[0][0]}))

    hours_out = [h for h in (_hour(r["published_at"]) for r in outliers) if h is not None]
    hours_rest = [h for h in (_hour(r["published_at"]) for r in others) if h is not None]
    if hours_out and hours_rest:
        hour, count = Counter(hours_out).most_common(1)[0]
        pct_out = _pct(count, len(hours_out))
        pct_rest = _pct(hours_rest.count(hour), len(hours_rest))
        if pct_out - pct_rest >= LIFT_MIN_PP:
            rule = {
                "hora_local": hour,
                "fuso": "America/Sao_Paulo",
                "pct_outliers": pct_out,
                "pct_demais": pct_rest,
            }
            plans.append(
                (
                    "mercado:horario",
                    "posting_time",
                    scope,
                    rule,
                    {**base, "lift_pp": pct_out - pct_rest},
                )
            )
    return plans


# ----- vidIQ opcional -------------------------------------------------------


def _recusado_por_credito(raw: Any) -> bool:
    """A resposta do vidIQ diz 'Not enough credits' em algum lugar: conta como sem crédito."""
    try:
        texto = json.dumps(raw, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return False
    return "not enough credits" in texto.lower()


def _resultado(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raw = {"resultado": raw}
    try:
        result = json.loads(json.dumps(raw, ensure_ascii=False, default=str))
        if not isinstance(result, dict):
            raise ValueError("resultado precisa ser um objeto")
        return result
    except (TypeError, ValueError):
        return {"status": "ERRO", "motivo": "resultado_nao_serializavel"}


async def _run_vidiq(
    vidiq: Mapping[str, Callable[[], Awaitable[dict]]] | None,
    guard: "CreditBudgetGuard | None",
) -> dict[str, Any]:
    """Chama cada tool do vidIQ e cobra o custo dela. Sem crédito vira status, nunca exceção.

    Cada tool passa pelo guard (que checa o teto por run e o ledger persistente de
    mês e dia) antes de rodar. Tool recusada não derruba as outras; erro de uma tool
    não derruba o estudo.
    """
    if not vidiq:
        return {"status": SEM_CREDITO, "motivo": "vidiq desligado", "tools": {}}
    if guard is None:
        return {"status": SEM_CREDITO, "motivo": "sem controle de créditos", "tools": {}}
    tools: dict[str, dict[str, Any]] = {}
    for name, call in vidiq.items():
        cost = VIDIQ_TOOL_COSTS.get(name)
        if cost is None:
            tools[name] = {"status": "ERRO", "motivo": "custo_desconhecido"}
            continue
        try:
            guard.authorize(name, cost)
        except CreditGuardError as exc:
            tools[name] = {"status": SEM_CREDITO, "motivo": str(exc)}
            continue
        try:
            raw = await call()
            if _recusado_por_credito(raw):
                tools[name] = {"status": SEM_CREDITO, "motivo": "Not enough credits"}
                continue
            guard.record(name, cost)
        except Exception as exc:  # noqa: BLE001 - erro do vidIQ não derruba o estudo
            tools[name] = {"status": "ERRO", "motivo": type(exc).__name__}
            continue
        tools[name] = {"status": "OK", "custo": cost, "resultado": _resultado(raw)}
    estados = {item["status"] for item in tools.values()}
    if "OK" in estados:
        status = "OK"
    elif SEM_CREDITO in estados:
        status = SEM_CREDITO
    else:
        status = "ERRO"
    return {"status": status, "tools": tools}


# ----- API pública ----------------------------------------------------------


async def study_market(
    *,
    research: dict,
    game: str,
    platform: str,
    today: date,
    storage: Path,
    patterns: "LearnedPatterns | None" = None,
    vidiq: Mapping[str, Callable[[], Awaitable[dict]]] | None = None,
    guard: "CreditBudgetGuard | None" = None,
    file_stem: str | None = None,
) -> dict:
    """Estuda o mercado a partir de um research já coletado e grava storage/market/<stem>.json.

    `stem` é a data (<dia>.json) por padrão; o estudo por jogo usa `<dia>-<jogo_slug>`.
    Sem rede aqui. A horas desde a publicação usa `generated_at` do research.
    """
    refs = _references(research, game)
    reference_time = _parse_dt(research.get("generated_at")) or datetime.now(UTC)
    for ref in refs:
        ref["vph"] = _vph(ref, reference_time)
    with_vph = [r for r in refs if r["vph"] is not None]

    motivo: str | None = None
    mediana: float | None = None
    outliers: list[dict] = []
    if refs and len(with_vph) < MIN_AMOSTRA:
        motivo = "amostra pequena"
    elif with_vph:
        mediana = statistics.median(r["vph"] for r in with_vph)
        if mediana <= 0:
            motivo = "mediana zero"
        else:
            limite = OUTLIER_FACTOR * mediana
            outliers = [r for r in with_vph if r["vph"] >= limite]
            if len(outliers) < MIN_AMOSTRA:
                motivo = "amostra pequena"

    outlier_ids = {r["video_id"] for r in outliers}
    others = [r for r in refs if r["video_id"] not in outlier_ids]
    if not refs:
        status = "SEM_DADOS"
    elif len(outliers) >= MIN_AMOSTRA:
        status = "ESTUDADO"
    else:
        status = "AMOSTRA_PEQUENA"

    created: list[str] = []
    ja_existentes: list[str] = []
    if patterns is not None and len(outliers) >= MIN_AMOSTRA:
        existing = {p.id for p in patterns.all()}
        for pid, kind, scope, rule, evidence in _plan_candidates(outliers, others, game, today):
            if pid in existing:
                ja_existentes.append(pid)
                continue
            patterns.add_candidate(pid, kind, scope, rule, evidence)
            created.append(pid)

    vidiq_result = await _run_vidiq(vidiq, guard)

    outliers_out = [
        {
            "video_id": r["video_id"],
            "titulo": r["title"],
            "canal": r["canal"],
            "vph": round(r["vph"], 2),
            "url": r["url"],
        }
        for r in sorted(outliers, key=lambda r: -r["vph"])
    ]
    others_out = [
        {"video_id": r["video_id"], "titulo": r["title"], "canal": r["canal"]}
        for r in others[:MAX_OTHERS_LISTED]
    ]
    data = {
        "data": today.isoformat(),
        "game": game,
        "platform": platform,
        "status": status,
        "motivo": motivo,
        "n_referencias": len(refs),
        "n_com_vph": len(with_vph),
        "n_outliers": len(outliers),
        "mediana_vph": round(mediana, 2) if mediana is not None else None,
        "outliers": outliers_out,
        "perfil_outliers": _profile(outliers),
        "perfil_demais": _profile(others),
        "demais": others_out,
        "candidatos": created,
        "ja_existentes": ja_existentes,
        "vidiq": vidiq_result,
    }
    path = write_json_atomic(
        Path(storage) / MARKET_DIR / f"{file_stem or today.isoformat()}.json", data
    )
    return {
        "status": status,
        "outliers": len(outliers),
        "candidatos": created,
        "ja_existentes": ja_existentes,
        "motivo": motivo,
        "path": str(path),
    }


def market_hints(storage: Path, *, days: int = 7) -> str:
    """Frases curtas com o que os outliers recentes têm em comum. Sem dados → ""."""
    folder = Path(storage) / MARKET_DIR
    if days < 1 or not folder.is_dir():
        return ""
    totals_out: dict[str, float] = dict.fromkeys(FEATURES, 0.0)
    totals_rest: dict[str, float] = dict.fromkeys(FEATURES, 0.0)
    n_out = 0
    n_rest = 0
    # Só o estudo do dia (AAAA-MM-DD.json). Os arquivos por jogo (<dia>-<slug>.json) ficam de fora.
    diarios = sorted(p for p in folder.glob("*.json") if _DIA_RE.match(p.name))
    for path in diarios[-days:]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for profile_key, totals, counter in (
            ("perfil_outliers", totals_out, "out"),
            ("perfil_demais", totals_rest, "rest"),
        ):
            profile = data.get(profile_key)
            if not isinstance(profile, dict):
                continue
            n = profile.get("n")
            if not isinstance(n, int) or n <= 0:
                continue
            for key in FEATURES:
                value = _number(profile.get(key))
                if value is not None:
                    totals[key] += value * n
            if counter == "out":
                n_out += n
            else:
                n_rest += n
    if n_out < MIN_AMOSTRA:
        return ""
    frases: list[tuple[float, str]] = []
    for key in FEATURES:
        pct_out = totals_out[key] / n_out
        if n_rest == 0 or pct_out < 50:
            continue
        pct_rest = totals_rest[key] / n_rest
        if pct_out - pct_rest >= LIFT_MIN_PP:
            frases.append((pct_out, f"{pct_out:.0f}% dos títulos que mais crescem {_FRASES[key]}."))
    frases.sort(key=lambda item: -item[0])
    return " ".join(texto for _, texto in frases[:5])
