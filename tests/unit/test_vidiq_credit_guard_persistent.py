"""CreditBudgetGuard with a persistent CreditLedger (spec 017).

The guard's in-memory checks run first; the persistent ledger adds the monthly
and daily caps that survive between runs and processes.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from src.infrastructure.vidiq.credit_guard import (
    CreditApprovalRequiredError,
    CreditBudgetGuard,
    CreditPolicy,
    InsufficientCreditsError,
)
from src.infrastructure.vidiq.credit_ledger import CreditLedger

TZ = ZoneInfo("America/Sao_Paulo")


class FakeClock:
    def __init__(self, when: datetime) -> None:
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def _policy(**overrides) -> CreditPolicy:
    values = {"allow_credit_usage": True, "max_credits_per_video": 1000}
    values.update(overrides)
    return CreditPolicy(**values)


def _ledger(tmp_path: Path, clock: FakeClock, **kwargs) -> CreditLedger:
    return CreditLedger(tmp_path / "credits.json", clock=clock, **kwargs)


def test_daily_cap_refuses_second_call_in_same_day(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, daily_cap=10)
    guard = CreditBudgetGuard(_policy(), persistent_ledger=ledger)

    guard.authorize("tool_a", 6)
    guard.record("tool_a", 6)

    with pytest.raises(InsufficientCreditsError, match="teto"):
        guard.authorize("tool_a", 6)


def test_monthly_cap_refuses_after_spending_across_days(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 1, 9, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, monthly_cap=20, daily_cap=1000)
    guard = CreditBudgetGuard(_policy(), persistent_ledger=ledger)

    guard.authorize("tool_a", 15)
    guard.record("tool_a", 15)

    clock.when = datetime(2026, 12, 2, 9, 0, tzinfo=TZ)
    with pytest.raises(InsufficientCreditsError, match="teto mensal"):
        guard.authorize("tool_a", 10)
    # Exactly the remaining monthly budget is still allowed.
    guard.authorize("tool_a", 5)


def test_unknown_cost_is_charged_assumed_cost_never_zero(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    # daily_cap below the assumed unknown cost (1.0): if the guard charged 0,
    # this authorize would pass. It must refuse.
    ledger = _ledger(tmp_path, clock, daily_cap=0.5)
    guard = CreditBudgetGuard(_policy(assumed_unknown_cost=1.0), persistent_ledger=ledger)

    with pytest.raises(InsufficientCreditsError, match="teto diário"):
        guard.authorize("tool_a", None)


def test_record_unknown_cost_stores_assumed_cost_as_observed(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, daily_cap=10)
    guard = CreditBudgetGuard(_policy(assumed_unknown_cost=1.0), persistent_ledger=ledger)

    guard.authorize("tool_a", None)
    guard.record("tool_a", None)

    snap = ledger.snapshot()
    assert snap["spent"] == pytest.approx(1.0)
    assert snap["tools"]["tool_a"] == {"cost": 1.0, "source": "observed"}


def test_record_known_cost_is_stored_as_server(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, daily_cap=10)
    guard = CreditBudgetGuard(_policy(), persistent_ledger=ledger)

    guard.authorize("tool_a", 6)
    guard.record("tool_a", 6)

    snap = ledger.snapshot()
    assert snap["spent"] == pytest.approx(6.0)
    assert snap["tools"]["tool_a"] == {"cost": 6.0, "source": "server"}


def test_second_guard_with_new_ledger_object_sees_first_guard_spend(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    first_guard = CreditBudgetGuard(
        _policy(), persistent_ledger=_ledger(tmp_path, clock, daily_cap=10)
    )
    first_guard.authorize("tool_a", 6)
    first_guard.record("tool_a", 6)

    second_guard = CreditBudgetGuard(
        _policy(), persistent_ledger=_ledger(tmp_path, clock, daily_cap=10)
    )
    # Fresh in-memory spent (per-run), but the persistent cap already holds 6.
    assert second_guard.spent == 0.0
    with pytest.raises(InsufficientCreditsError, match="teto diário"):
        second_guard.authorize("tool_a", 6)


def test_guard_without_persistent_ledger_is_unchanged_and_writes_nothing(tmp_path: Path) -> None:
    guard = CreditBudgetGuard(_policy(max_credits_per_video=10))

    guard.authorize("tool_a", 4)
    guard.record("tool_a", 4)
    guard.authorize("tool_a", None)
    guard.record("tool_a", None)

    assert guard.spent == pytest.approx(5.0)
    assert list(tmp_path.iterdir()) == []


def test_approval_not_granted_is_refused_before_ledger_is_touched(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    ledger = _ledger(tmp_path, clock, daily_cap=10)
    guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=False), persistent_ledger=ledger)

    with pytest.raises(CreditApprovalRequiredError):
        guard.authorize("tool_a", 1)

    assert not (tmp_path / "credits.json").exists()
    assert not ledger.lock_path.exists()
