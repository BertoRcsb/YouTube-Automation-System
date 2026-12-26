"""Persistent vidIQ credit ledger (monthly and daily caps).

The in-memory guard in ``credit_guard`` resets per run. This ledger keeps the
count between executions in a JSON file so the monthly and daily caps hold
across processes.

File format::

    {
      "month": "AAAA-MM",
      "spent": 0.0,
      "daily": {"AAAA-MM-DD": 0.0},
      "tools": {"<tool>": {"cost": 0.0, "source": "server" | "observed"}}
    }

Unknown costs are never treated as zero: ``can_spend(None)`` refuses.
A corrupt file is moved aside to ``<name>.corrupt`` (never deleted) and the
ledger starts empty.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import IO, Any, TypeGuard, overload
from zoneinfo import ZoneInfo

import structlog

from src.infrastructure import file_locks

logger = structlog.get_logger(__name__)

_TZ = ZoneInfo("America/Sao_Paulo")
_VALID_SOURCES = ("server", "observed")
_EPS = 1e-9


def _project_root() -> Path:
    """Walk up from this file to the directory holding pyproject.toml, else cwd."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd()


def _default_clock() -> datetime:
    return datetime.now(_TZ)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_shape(data: Any) -> TypeGuard[dict[str, Any]]:
    if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):
        return False
    if not isinstance(data.get("month"), str):
        return False
    if not _is_number(data.get("spent")):
        return False
    if not isinstance(data.get("daily"), dict) or not all(
        _is_number(v) for v in data["daily"].values()
    ):
        return False
    tools = data.get("tools")
    if not isinstance(tools, dict):
        return False
    return all(isinstance(t, dict) and _is_number(t.get("cost")) for t in tools.values())


class CreditLedger:
    def __init__(
        self,
        path: Path | None = None,
        *,
        monthly_cap: int = 2000,
        daily_cap: int = 70,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = (
            Path(path)
            if path is not None
            else _project_root() / "storage" / "vidiq" / "credits.json"
        )
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self.monthly_cap = monthly_cap
        self.daily_cap = daily_cap
        self._clock = clock or _default_clock

    # ----- time -----------------------------------------------------------
    def _month_key(self) -> str:
        return self._clock().strftime("%Y-%m")

    def _day_key(self) -> str:
        return self._clock().strftime("%Y-%m-%d")

    # ----- file handling (always called under the lock) -------------------
    def _acquire(self) -> IO[str]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.lock_path, "a+", encoding="utf-8")  # noqa: SIM115 - released in _with_state
        file_locks.lock(handle)
        return handle

    def _quarantine(self) -> None:
        target = self.path.with_name(self.path.name + ".corrupt")
        n = 1
        while target.exists():
            target = self.path.with_name(f"{self.path.name}.corrupt.{n}")
            n += 1
        os.replace(self.path, target)
        logger.warning("vidiq_credit_ledger_corrupt_quarantined", moved_to=str(target))

    def _read_raw(self) -> dict[str, Any] | None:
        """Parsed file content, or None when absent or corrupt (corrupt is moved aside)."""
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._quarantine()
            return None
        if not _valid_shape(data):
            self._quarantine()
            return None
        return data

    def _load(self) -> dict[str, Any]:
        """Current-month state. A month change zeroes spent and daily, keeps tools."""
        month = self._month_key()
        data = self._read_raw()
        if data is None:
            state: dict[str, Any] = {"month": month, "spent": 0.0, "daily": {}, "tools": {}}
        elif data["month"] != month:
            state = {"month": month, "spent": 0.0, "daily": {}, "tools": data["tools"]}
        else:
            state = data
        return state

    def _save(self, state: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".credits-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(state, fh, ensure_ascii=False, indent=2, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    @overload
    def _with_state(self, mutate: None = None) -> dict[str, Any]: ...

    @overload
    def _with_state[T](self, mutate: Callable[[dict[str, Any]], T]) -> T: ...

    def _with_state[T](
        self, mutate: Callable[[dict[str, Any]], T] | None = None
    ) -> dict[str, Any] | T:
        """Run ``mutate`` on the locked state and persist it; without ``mutate`` just read."""
        handle = self._acquire()
        try:
            state = self._load()
            if mutate is None:
                return state
            result = mutate(state)
            self._save(state)
            return result
        finally:
            file_locks.unlock(handle)
            handle.close()

    # ----- public API -------------------------------------------------------
    def remaining_month(self) -> float:
        state = self._with_state()
        return max(0.0, self.monthly_cap - float(state["spent"]))

    def remaining_today(self) -> float:
        state = self._with_state()
        return max(0.0, self.daily_cap - float(state["daily"].get(self._day_key(), 0.0)))

    def can_spend(self, cost: float | None) -> tuple[bool, str]:
        if cost is None:
            return False, "custo desconhecido"
        state = self._with_state()
        spent = float(state["spent"])
        if spent + cost > self.monthly_cap + _EPS:
            return (
                False,
                f"teto mensal de {self.monthly_cap} créditos atingido (gasto no mês {spent:g})",
            )
        today = float(state["daily"].get(self._day_key(), 0.0))
        if today + cost > self.daily_cap + _EPS:
            return (
                False,
                f"teto diário de {self.daily_cap} créditos atingido (gasto hoje {today:g})",
            )
        return True, "ok"

    def record(self, tool: str, cost: float | None, source: str = "observed") -> None:
        if cost is None:
            raise ValueError("custo desconhecido não pode ser registrado como zero")
        if cost < 0:
            raise ValueError("custo negativo não é permitido")
        if source not in _VALID_SOURCES:
            raise ValueError(f"source inválido: {source!r}")

        def mutate(state: dict[str, Any]) -> None:
            day = self._day_key()
            state["spent"] = round(float(state["spent"]) + cost, 6)
            state["daily"][day] = round(float(state["daily"].get(day, 0.0)) + cost, 6)
            state["tools"][tool] = {"cost": float(cost), "source": source}

        self._with_state(mutate)
        logger.info("vidiq_credit_ledger_recorded", tool=tool, cost=cost, source=source)

    def known_cost(self, tool: str) -> float | None:
        entry = self._with_state()["tools"].get(tool)
        if not isinstance(entry, dict):
            return None
        return float(entry["cost"])

    def snapshot(self) -> dict:
        return self._with_state()
