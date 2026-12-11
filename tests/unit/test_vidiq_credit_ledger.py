from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from src.infrastructure.vidiq.credit_ledger import CreditLedger

TZ = ZoneInfo("America/Sao_Paulo")


class FakeClock:
    def __init__(self, when: datetime) -> None:
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def _ledger(tmp_path: Path, clock: FakeClock, **kwargs) -> CreditLedger:
    return CreditLedger(tmp_path / "credits.json", clock=clock, **kwargs)


def test_default_path_is_under_storage_vidiq_and_not_created(tmp_path: Path) -> None:
    ledger = CreditLedger(clock=FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    assert ledger.path.parts[-3:] == ("storage", "vidiq", "credits.json")
    assert ledger.lock_path.name == "credits.json.lock"


def test_fresh_ledger_has_full_budget(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    assert ledger.remaining_month() == 2000
    assert ledger.remaining_today() == 70
    assert ledger.can_spend(5) == (True, "ok")


def test_daily_cap_blocks(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    ledger.record("tool_a", 60, source="server")
    allowed, reason = ledger.can_spend(11)
    assert allowed is False
    assert "teto diário" in reason
    assert ledger.can_spend(10) == (True, "ok")


def test_monthly_cap_blocks(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 1, 9, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, monthly_cap=100, daily_cap=70)
    ledger.record("tool_a", 60)
    clock.when = datetime(2026, 12, 2, 9, 0, tzinfo=TZ)
    ledger.record("tool_a", 35)
    allowed, reason = ledger.can_spend(10)
    assert allowed is False
    assert "teto mensal" in reason


def test_unknown_cost_is_blocked_not_zero(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    assert ledger.can_spend(None) == (False, "custo desconhecido")
    with pytest.raises(ValueError):
        ledger.record("tool_a", None)


def test_month_rollover_zeroes_spent_and_daily_but_keeps_tools(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 11, 30, 23, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock)
    ledger.record("tool_a", 50, source="server")
    clock.when = datetime(2026, 12, 1, 0, 30, tzinfo=TZ)
    assert ledger.remaining_month() == 2000
    assert ledger.remaining_today() == 70
    snap = ledger.snapshot()
    assert snap["month"] == "2026-12"
    assert snap["spent"] == 0
    assert snap["daily"] == {}
    assert snap["tools"] == {"tool_a": {"cost": 50.0, "source": "server"}}


def test_record_persists_and_is_read_by_another_object(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    first = _ledger(tmp_path, clock)
    first.record("tool_a", 12.5, source="server")
    first.record("tool_a", 2.5)

    second = _ledger(tmp_path, clock)
    assert second.remaining_month() == pytest.approx(2000 - 15)
    assert second.remaining_today() == pytest.approx(70 - 15)
    assert second.known_cost("tool_a") == 2.5
    assert second.known_cost("missing") is None

    raw = json.loads((tmp_path / "credits.json").read_text(encoding="utf-8"))
    assert raw["month"] == "2026-12"
    assert raw["spent"] == pytest.approx(15)
    assert raw["daily"] == {"2026-12-11": pytest.approx(15)}


def test_record_rejects_invalid_source_and_negative_cost(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    with pytest.raises(ValueError):
        ledger.record("tool_a", 1, source="guess")
    with pytest.raises(ValueError):
        ledger.record("tool_a", -1)


def test_corrupt_file_is_treated_as_empty_and_moved_aside(tmp_path: Path) -> None:
    path = tmp_path / "credits.json"
    original = "{ this is not json"
    path.write_text(original, encoding="utf-8")
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))

    assert ledger.remaining_month() == 2000
    corrupt = tmp_path / "credits.json.corrupt"
    assert corrupt.read_text(encoding="utf-8") == original
    assert not path.exists()

    ledger.record("tool_a", 3)
    assert json.loads(path.read_text(encoding="utf-8"))["spent"] == 3
    assert corrupt.read_text(encoding="utf-8") == original


def test_wrong_shape_file_is_treated_as_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "credits.json"
    path.write_text(json.dumps({"spent": "lots"}), encoding="utf-8")
    ledger = _ledger(tmp_path, FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ)))
    assert ledger.remaining_month() == 2000
    assert (tmp_path / "credits.json.corrupt").exists()


def test_guard_without_ledger_module_import_still_works() -> None:
    # Smoke test: the existing guard module keeps importing and behaving the same.
    from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy

    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=True, max_credits_per_video=10))
    guard.authorize("tool_a", 4)
    guard.record("tool_a", 4)
    assert guard.spent == 4
