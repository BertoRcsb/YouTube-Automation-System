from __future__ import annotations

from dataclasses import dataclass, field

import structlog

from src.infrastructure.vidiq.credit_ledger import CreditLedger

logger = structlog.get_logger(__name__)


class CreditGuardError(Exception):
    blocker = "VIDIQ_CREDIT_APPROVAL_REQUIRED"


class CreditApprovalRequiredError(CreditGuardError):
    """Credited call attempted without per-run authorization."""

    blocker = "VIDIQ_CREDIT_APPROVAL_REQUIRED"


class InsufficientCreditsError(CreditGuardError):
    """Balance (or per-video budget) cannot cover the requested call."""

    blocker = "VIDIQ_CREDITS_INSUFFICIENT"


@dataclass(slots=True)
class CreditPolicy:
    allow_credit_usage: bool = False
    max_credits_per_video: float = 50.0
    min_credit_reserve: float = 0.0
    # When True, calls whose cost the server did not disclose are refused.
    # Default False: vidIQ legitimately does not disclose cost for some tools,
    # so refusing would break normal operation. The leak is closed instead by
    # charging `assumed_unknown_cost` -- see authorize()/record().
    require_known_cost: bool = False
    # Charged when the server does not disclose a cost. NEVER 0.0: an unknown
    # cost that debits nothing lets a run overspend without limit.
    assumed_unknown_cost: float = 1.0


@dataclass(slots=True)
class CreditBudgetGuard:
    """Guards paid vidIQ calls.

    Costs are never hardcoded: a cost is only known when discovered from
    the server (tool metadata or a prior result). Unknown costs require
    explicit per-run authorization.

    Lifecycle: initialize_run() resets the ledger/spent for each new analysis.
    """

    policy: CreditPolicy
    balance: float | None = None
    spent: float = 0.0
    ledger: list[dict] = field(default_factory=list)
    # Spec 017: monthly/daily caps that survive between runs. None keeps the
    # historical per-run behaviour. Refunds are not credited back (conservative).
    persistent_ledger: CreditLedger | None = None

    def initialize_run(self, balance: float | None = None) -> None:
        """Reset guard state for a new analysis run.

        Sets a fresh balance and clears accumulated spend from the prior run,
        but preserves the policy (allow_credit_usage, max_credits_per_video, etc).
        """
        self.balance = balance
        self.spent = 0.0
        self.ledger.clear()
        logger.info("vidiq_guard_initialized", balance=balance)

    def authorize(self, tool: str, cost: float | None) -> None:
        """Raise unless a (possibly) credited call to ``tool`` may proceed."""
        if not self.policy.allow_credit_usage:
            raise CreditApprovalRequiredError(
                f"Credited tool '{tool}' requires approval (VIDIQ_ALLOW_CREDIT_USAGE=false); "
                "re-run with VIDIQ_CREDITS=1 to authorize this execution"
            )

        if cost is None:
            if self.policy.require_known_cost:
                raise CreditApprovalRequiredError(
                    f"Cost of tool '{tool}' is UNKNOWN and policy requires a known cost"
                )
            # Do not return early: an unrecorded call bypasses the per-video cap
            # entirely. Charge the assumed cost and run the same budget checks.
            cost = self.policy.assumed_unknown_cost
            logger.warning(
                "vidiq_credit_cost_unknown_charged_assumed",
                tool=tool,
                assumed_cost=cost,
            )

        if self.spent + cost > self.policy.max_credits_per_video:
            raise InsufficientCreditsError(
                f"Tool '{tool}' cost {cost} would exceed VIDIQ_MAX_CREDITS_PER_VIDEO="
                f"{self.policy.max_credits_per_video} (spent {self.spent})"
            )

        if (
            self.balance is not None
            and self.balance - self.spent - cost < self.policy.min_credit_reserve
        ):
            raise InsufficientCreditsError(
                f"Tool '{tool}' cost {cost} would break VIDIQ_MIN_CREDIT_RESERVE="
                f"{self.policy.min_credit_reserve} (balance {self.balance}, spent {self.spent})"
            )

        if self.persistent_ledger is not None:
            allowed, reason = self.persistent_ledger.can_spend(cost)
            if not allowed:
                raise InsufficientCreditsError(f"Tool '{tool}' cost {cost} refused: {reason}")

    def record(self, tool: str, cost: float | None) -> None:
        """Record a completed credited call."""
        charged = self.policy.assumed_unknown_cost if cost is None else cost
        self.ledger.append({"tool": tool, "cost": cost, "charged": charged})
        self.spent += charged
        if self.persistent_ledger is not None:
            self.persistent_ledger.record(
                tool, charged, source="server" if cost is not None else "observed"
            )
        logger.info("vidiq_credit_recorded", tool=tool, cost=cost, spent=self.spent)

    def restore(self, tool: str, cost: float | None) -> None:
        """Restore a previously committed cost after process recovery."""
        charged = self.policy.assumed_unknown_cost if cost is None else cost
        self.ledger.append(
            {"tool": tool, "cost": cost, "charged": charged, "source": "persisted_job"}
        )
        self.spent += charged
        logger.info("vidiq_credit_restored", tool=tool, cost=cost, spent=self.spent)

    def refund(self, tool: str, cost: float | None) -> None:
        """Record a provider refund and release the committed run budget."""
        # Mirrors record()/restore(): an unknown cost was charged the assumed
        # amount, so the refund has to release the same amount or the budget
        # would stay permanently debited.
        charged = self.policy.assumed_unknown_cost if cost is None else cost
        self.ledger.append(
            {"tool": tool, "cost": cost, "charged": charged, "source": "provider_refund"}
        )
        self.spent = max(0.0, self.spent - charged)
        logger.info("vidiq_credit_refunded", tool=tool, cost=cost, spent=self.spent)
