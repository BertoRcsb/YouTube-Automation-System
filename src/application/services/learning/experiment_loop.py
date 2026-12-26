"""Laço dos experimentos de capa e metadados (spec 017).

Ao aplicar uma troca, mede-se a janela de calendário de 7 dias antes (linha de base)
do vídeo e do canal inteiro (controle). Depois de vencida a janela, mede-se a janela
de 7 dias depois e chama-se ``close_experiment``. O canal inteiro no mesmo período
desconta mudanças gerais do canal.

Regras:
- a fonte de métricas é injetada (``MetricsSource``); o adaptador real é
  ``AnalyticsMetricsSource``;
- ausência de dado nunca vira zero: a coluna ausente fica ``None``;
- sem linha de base utilizável não há experimento (``SEM_DADOS``);
- erro de métrica no fechamento deixa o experimento aberto (``erros``);
- nada é desfeito aqui: reversões aparecem só na lista ``rollback``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from src.application.services.learned_patterns import KINDS as PATTERN_KINDS
from src.application.services.learned_patterns import LearnedPatterns
from src.application.services.learning.experiments import (
    VALID_WINDOWS,
    close_experiment,
    due_experiments,
    open_experiment,
)

Window = dict[str, float | None]
COMPARED_KEYS = ("views", "minutes_watched", "avg_view_percentage", "subscribers_gained")

# Colunas da API de Analytics para cada chave interna. None = a API não devolve essa
# métrica para o canal inteiro (get_channel_totals não pede averageViewPercentage).
_VIDEO_COLUMNS: dict[str, str | None] = {
    "views": "views",
    "minutes_watched": "estimatedMinutesWatched",
    "avg_view_percentage": "averageViewPercentage",
    "subscribers_gained": "subscribersGained",
}
_CHANNEL_COLUMNS: dict[str, str | None] = {
    "views": "views",
    "minutes_watched": "estimatedMinutesWatched",
    "avg_view_percentage": None,
    "subscribers_gained": "subscribersGained",
}


class MetricsSource(Protocol):
    """Fonte de métricas por janela de calendário (datas inclusivas)."""

    async def video_window(self, video_id: str, start: date, end: date) -> Window: ...

    async def channel_window(self, start: date, end: date) -> Window: ...


class AnalyticsReader(Protocol):
    """Parte do YouTubeAnalyticsClient usada aqui (os métodos são assíncronos)."""

    async def get_video_metrics(
        self, video_ids: list[str], start: date, end: date
    ) -> list[dict]: ...

    async def get_channel_totals(self, start: date, end: date) -> dict: ...


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _normalize(window: Mapping[str, Any] | None) -> Window:
    source = window or {}
    return {key: _number(source.get(key)) for key in COMPARED_KEYS}


# Padrões que só vencem com janela de "depois" maior que a da base (spec 018, T23).
# Ex.: cover:estudo_018 fecha com 14 dias depois, mesmo se o registro tiver window_days=7.
PATTERN_MIN_DAYS: dict[str, int] = {"cover:estudo_018": 14}
# Base + depois do vídeo (views brutas) abaixo disso não promove nem desfaz.
MIN_VIEWS_SAMPLE = 50
SAMPLE_WAIT_DAYS = 28
# Taxas (percentual médio) não se dividem pelo número de dias; contagens se dividem.
_RATE_KEYS = frozenset({"avg_view_percentage"})


def after_window_days(window_days: int, pattern_id: str | None) -> int:
    """Dias da janela "depois": a da base, ou o mínimo do padrão se for maior."""
    minimum = PATTERN_MIN_DAYS.get(pattern_id, 0) if pattern_id is not None else 0
    return max(int(window_days), minimum)


def _per_base_days(window: Window, factor: float) -> Window:
    """Normaliza o "depois" para o tamanho da base (factor = dias da base / dias do depois)."""
    return {
        key: (value * factor if value is not None and key not in _RATE_KEYS else value)
        for key, value in window.items()
    }


def _baseline_views(item: dict[str, Any]) -> float:
    value = ((item.get("dimensions") or {}).get("baseline") or {}).get("views")
    return _number(value) or 0.0


def _baseline_bounds(applied_day: date, window_days: int) -> tuple[date, date]:
    return applied_day - timedelta(days=window_days), applied_day - timedelta(days=1)


def _after_bounds(applied_day: date, window_days: int) -> tuple[date, date]:
    return applied_day, applied_day + timedelta(days=window_days - 1)


class AnalyticsMetricsSource:
    """Adapta o YouTubeAnalyticsClient ao protocolo ``MetricsSource``."""

    def __init__(self, client: AnalyticsReader):
        self._client = client

    async def video_window(self, video_id: str, start: date, end: date) -> Window:
        rows = await self._client.get_video_metrics([video_id], start, end)
        row = next((item for item in rows if str(item.get("video")) == video_id), None)
        if row is None:
            return _normalize(None)
        return _map_columns(row, _VIDEO_COLUMNS)

    async def channel_window(self, start: date, end: date) -> Window:
        totals = await self._client.get_channel_totals(start, end)
        return _map_columns(totals, _CHANNEL_COLUMNS)


def _map_columns(row: Mapping[str, Any], columns: dict[str, str | None]) -> Window:
    result: Window = {}
    for key in COMPARED_KEYS:
        column = columns.get(key)
        result[key] = _number(row.get(column)) if column else None
    return result


async def open_after_apply(
    base_dir: Path,
    *,
    source: MetricsSource,
    video_id: str,
    kind: str,
    before_sha256: str,
    after_sha256: str,
    applied_at: datetime,
    pattern_id: str | None = None,
    window_days: int = 7,
) -> dict:
    """Mede a linha de base (vídeo e canal) e abre o experimento.

    Returns:
        {"status": "ABERTO", "key": ...}, {"status": "RECUSADO", "motivo": ...} when
        ``open_experiment`` refuses, or {"status": "SEM_DADOS", "motivo": ...} when the
        baseline cannot be measured (nothing is recorded).
    """
    if window_days not in VALID_WINDOWS:
        return {"status": "RECUSADO", "motivo": f"window_days deve ser um de {VALID_WINDOWS}"}
    start, end = _baseline_bounds(applied_at.date(), window_days)
    try:
        baseline = _normalize(await source.video_window(video_id, start, end))
        control = _normalize(await source.channel_window(start, end))
    except Exception as exc:
        return {"status": "SEM_DADOS", "motivo": f"fonte de métricas falhou: {exc}"}
    if not _has_positive_views(baseline):
        return {"status": "SEM_DADOS", "motivo": "linha de base do vídeo sem views"}
    if not _has_positive_views(control):
        return {"status": "SEM_DADOS", "motivo": "linha de base do canal sem views"}
    try:
        key = open_experiment(
            base_dir,
            video_id=video_id,
            kind=kind,
            before_sha256=before_sha256,
            after_sha256=after_sha256,
            applied_at=applied_at,
            pattern_id=pattern_id,
            baseline=baseline,
            control_before=control,
            window_days=window_days,
        )
    except ValueError as exc:
        return {"status": "RECUSADO", "motivo": str(exc)}
    return {"status": "ABERTO", "key": key}


def _has_positive_views(window: Window) -> bool:
    views = window.get("views")
    return views is not None and views > 0


def _has_views(window: Window) -> bool:
    return window.get("views") is not None


def _promote_pattern(
    patterns: LearnedPatterns,
    *,
    pattern_id: str,
    kind: str,
    key: str,
    primary_ratio: float | None,
) -> bool:
    """Garante o candidato e promove. Devolve True só se promoveu agora."""
    if kind not in PATTERN_KINDS:
        raise ValueError(
            f"kind {kind!r} não tem padrão aprendido (aceitos: {sorted(PATTERN_KINDS)})"
        )
    evidence = {"experiment_key": key, "views_ratio": primary_ratio, "source": "experiment_loop"}
    current = next((pattern for pattern in patterns.all() if pattern.id == pattern_id), None)
    if current is None:
        patterns.add_candidate(pattern_id, kind, scope={}, rule={}, evidence=evidence)
    elif current.status == "baseline":
        return False
    elif current.status != "candidate":
        raise ValueError(f"padrão {pattern_id!r} está em {current.status!r}; não promove")
    patterns.promote(pattern_id, evidence=evidence)
    return True


async def close_due(
    base_dir: Path,
    *,
    source: MetricsSource,
    now: datetime,
    patterns: LearnedPatterns | None = None,
) -> dict:
    """Fecha os experimentos cuja janela "depois" já venceu. Nunca levanta exceção.

    A janela do "depois" é a da base, salvo padrão em ``PATTERN_MIN_DAYS``. O "depois"
    é normalizado para o tamanho da base (vídeo e canal). Com base + depois abaixo de
    ``MIN_VIEWS_SAMPLE`` views, o experimento fica aberto na lista ``aguardando`` até
    ``SAMPLE_WAIT_DAYS`` dias; depois disso fecha como ``sem_amostra``.
    """
    report: dict[str, list] = {"fechados": [], "promovidos": [], "rollback": [], "erros": []}
    try:
        due = due_experiments(base_dir, now)
    except Exception as exc:
        report["erros"].append({"motivo": f"ledger: {exc}"})
        return report

    for item in due:
        key = item["key"]
        video_id = item["video_id"]
        try:
            applied_at = datetime.fromisoformat(item["applied_at"])
            base_days = int(item["window_days"])
            after_days = after_window_days(base_days, item.get("pattern_id"))
            if applied_at + timedelta(days=after_days) > now:
                continue  # janela estendida pelo padrão ainda não venceu
            start, end = _after_bounds(applied_at.date(), after_days)
            raw_after = _normalize(await source.video_window(video_id, start, end))
            raw_control = _normalize(await source.channel_window(start, end))
        except Exception as exc:
            report["erros"].append(
                {"key": key, "video_id": video_id, "motivo": f"fonte de métricas falhou: {exc}"}
            )
            continue
        if not _has_views(raw_after) or not _has_views(raw_control):
            # Sem dado ainda (ex.: atraso do relatório) não fecha: fica aberto para a próxima rodada.
            report["erros"].append(
                {
                    "key": key,
                    "video_id": video_id,
                    "motivo": "sem views no período depois; continua aberto",
                }
            )
            continue

        sample = _baseline_views(item) + (raw_after.get("views") or 0.0)
        sem_amostra = False
        if sample < MIN_VIEWS_SAMPLE:
            deadline = applied_at + timedelta(days=SAMPLE_WAIT_DAYS)
            if now < deadline:
                report.setdefault("aguardando", []).append(
                    {
                        "key": key,
                        "video_id": video_id,
                        "views_amostra": sample,
                        "minimo": MIN_VIEWS_SAMPLE,
                        "fecha_sem_amostra_em": deadline.isoformat(),
                        "motivo": "amostra abaixo do mínimo; continua aberto",
                    }
                )
                continue
            sem_amostra = True

        factor = base_days / after_days
        after = _per_base_days(raw_after, factor)
        control_after = _per_base_days(raw_control, factor)
        try:
            result = close_experiment(
                base_dir,
                key,
                after=after,
                control_after=control_after,
                now=now,
                sem_amostra=sem_amostra,
            )
        except Exception as exc:
            report["erros"].append({"key": key, "video_id": video_id, "motivo": str(exc)})
            continue

        verdict = result["verdict"]
        report["fechados"].append(
            {"key": key, "video_id": video_id, "kind": result["kind"], "verdict": verdict}
        )
        if verdict == "rollback":
            report["rollback"].append(video_id)

        pattern_id = item.get("pattern_id")
        if result["eligible_for_pattern"] and pattern_id and patterns is not None:
            try:
                promoted = _promote_pattern(
                    patterns,
                    pattern_id=pattern_id,
                    kind=result["kind"],
                    key=key,
                    primary_ratio=result["ratios"].get("views"),
                )
            except Exception as exc:
                report["erros"].append(
                    {"key": key, "video_id": video_id, "motivo": f"padrão: {exc}"}
                )
                continue
            if promoted:
                report["promovidos"].append(pattern_id)

    return report


__all__ = [
    "AnalyticsMetricsSource",
    "MetricsSource",
    "close_due",
    "open_after_apply",
]
