"""Conferência prévia do `iniciar`: lê o estado da sessão e não escreve nada."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

GB = 1024**3
DISK_BLOCK_GB = 6
DISK_WARN_GB = 15


def _default_reader_available() -> bool:
    try:
        from src.application.services.daily_game_events import QwenCpu

        return QwenCpu.from_environment() is not None
    except Exception:
        return False


def _default_disk_free(path: Path) -> int:
    return shutil.disk_usage(path).free


def _check(nome: str, status: str, detalhe: str) -> dict:
    return {"nome": nome, "status": status, "detalhe": detalhe}


def _session_age(state: dict, today: date) -> dict:
    raw = state.get("date")
    try:
        session_day = date.fromisoformat(str(raw))
    except ValueError:
        return _check("idade_da_sessao", "BLOQUEIO", f"data da sessão inválida: {raw!r}.")
    delta = (today - session_day).days
    if abs(delta) > 1:
        if delta > 0:
            detalhe = (
                f"a sessão é de {delta} dias atrás; use --session-id da live de hoje."
            )
        else:
            detalhe = (
                f"a sessão é de {-delta} dias no futuro; use --session-id da live de hoje."
            )
        return _check("idade_da_sessao", "BLOQUEIO", detalhe)
    return _check("idade_da_sessao", "OK", f"sessão de {session_day.isoformat()}.")


def _live_package(state: dict) -> dict:
    package = state.get("live_package")
    if not package:
        return _check("pacote_da_live", "BLOQUEIO", "pacote da live não foi preparado.")
    if not Path(package).is_file():
        return _check("pacote_da_live", "BLOQUEIO", "o arquivo do pacote da live não existe.")
    return _check("pacote_da_live", "OK", "pacote da live pronto.")


def _cover(state: dict) -> dict:
    art = (state.get("art") or {}).get("live")
    if not art:
        return _check("capa", "BLOQUEIO", "capa da live não foi anexada.")
    if not art.get("valid"):
        return _check("capa", "BLOQUEIO", "capa da live está marcada como inválida.")
    path = art.get("path")
    if not path or not Path(path).is_file():
        return _check("capa", "BLOQUEIO", "o arquivo da capa da live não existe.")
    return _check("capa", "OK", "capa da live anexada.")


def _disk(storage: Path, disk_free: Callable[[Path], int]) -> dict:
    try:
        free_gb = disk_free(storage) / GB
    except Exception:
        return _check("espaco_em_disco", "AVISO", "não consegui medir o espaço livre em disco.")
    detalhe = f"{free_gb:.1f} GB livres."
    if free_gb < DISK_BLOCK_GB:
        return _check(
            "espaco_em_disco",
            "BLOQUEIO",
            f"{detalhe} Abaixo de {DISK_BLOCK_GB} GB; libere espaço antes da live.",
        )
    if free_gb < DISK_WARN_GB:
        return _check(
            "espaco_em_disco",
            "AVISO",
            f"{detalhe} Abaixo de {DISK_WARN_GB} GB; a finalização baixa a gravação inteira (uns 4 GB).",
        )
    return _check("espaco_em_disco", "OK", detalhe)


def _reader(reader_available: Callable[[], bool]) -> dict:
    if reader_available():
        return _check("leitor_de_cenas", "OK", "leitor de cenas disponível.")
    return _check(
        "leitor_de_cenas",
        "AVISO",
        "sem o leitor de cenas a live não gera Shorts sozinha; veja a skill saude-do-sistema.",
    )


def _text_ai(which: Callable[[str], str | None]) -> dict:
    if which("claude") or which("codex"):
        return _check("ia_de_texto", "OK", "IA de texto disponível.")
    return _check(
        "ia_de_texto",
        "AVISO",
        "sem IA de texto o texto cai no banco de frases.",
    )


def start_preflight(
    state: dict,
    *,
    today: date,
    storage: Path,
    which: Callable[[str], str | None] = shutil.which,
    disk_free: Callable[[Path], int] | None = None,
    reader_available: Callable[[], bool] | None = None,
) -> dict:
    """Confere a sessão antes de ativar a live. Função pura: não escreve arquivos."""
    disk_free = disk_free or _default_disk_free
    reader_available = reader_available or _default_reader_available

    checks: list[dict] = []
    if state.get("ended_at"):
        checks.append(_check("sessao", "BLOQUEIO", "a sessão já foi encerrada."))
    else:
        checks.append(_check("sessao", "OK", "sessão aberta."))
    checks.append(_session_age(state, today))
    checks.append(_live_package(state))
    checks.append(_cover(state))
    checks.append(_disk(Path(storage), disk_free))
    checks.append(_reader(reader_available))
    checks.append(_text_ai(which))

    statuses = {item["status"] for item in checks}
    if "BLOQUEIO" in statuses:
        status = "BLOQUEADO"
    elif "AVISO" in statuses:
        status = "AVISOS"
    else:
        status = "OK"
    return {"status": status, "checks": checks}
