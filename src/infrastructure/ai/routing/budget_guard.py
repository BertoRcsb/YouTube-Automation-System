from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from os import environ
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.infrastructure.ai.routing.profiles import ProviderTier

import structlog

logger = structlog.get_logger(__name__)


class LLMBudgetGuardError(Exception):
    """Base class for LLM budget guard exceptions."""

    blocker = "LLM_BUDGET_ERROR"


class LLMBudgetApprovalRequiredError(LLMBudgetGuardError):
    """LLM call attempted without required approval.

    Raised when:
    - A PAID provider is used but allow_paid_usage=False
    - Cost is unknown but require_known_cost=True
    """

    blocker = "LLM_PAID_USAGE_APPROVAL_REQUIRED"


class LLMBudgetExhaustedError(LLMBudgetGuardError):
    """Budget limit exceeded for this run or day.

    Raised when:
    - Estimated cost would exceed max_usd_per_run
    - Estimated cost would exceed max_usd_per_day
    """

    blocker = "LLM_BUDGET_EXHAUSTED"


@dataclass(slots=True)
class LLMBudgetPolicy:
    """Policy for controlling LLM API spend.

    Attributes:
        allow_paid_usage: If False, reject all PAID providers (default CLOSED).
        max_usd_per_run: Maximum spend for a single run (default $2.00).
        max_usd_per_day: Maximum spend across all runs in a calendar day (default $10.00).
        require_known_cost: If True, reject calls whose cost is unknown (default True).
            This prevents budget leaks from undisclosed costs.
    """

    allow_paid_usage: bool = False
    max_usd_per_run: float = 2.00
    max_usd_per_day: float = 10.00
    require_known_cost: bool = True
    # Custo debitado quando o provider nao informa o preco e require_known_cost=False.
    # NUNCA 0.0: custo desconhecido que nao debita nada dribla o teto -- foi
    # exatamente esse o vazamento corrigido no CreditBudgetGuard do vidIQ.
    assumed_unknown_usd: float = 0.25

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LLMBudgetPolicy:
        """Load policy from environment variables.

        Environment variables:
        - LLM_ALLOW_PAID_USAGE: "true"/"1" to enable (default False)
        - LLM_MAX_USD_PER_RUN: float (default 2.00)
        - LLM_MAX_USD_PER_DAY: float (default 10.00)
        - LLM_REQUIRE_KNOWN_COST: "true"/"1" to require (default True)

        Args:
            env: Environment dict (defaults to os.environ).

        Returns:
            LLMBudgetPolicy instance.
        """
        if env is None:
            env = environ

        allow_paid = _parse_bool(env.get("LLM_ALLOW_PAID_USAGE"), default=False)
        max_run = _parse_float(env.get("LLM_MAX_USD_PER_RUN"), default=2.00)
        max_day = _parse_float(env.get("LLM_MAX_USD_PER_DAY"), default=10.00)
        require_known = _parse_bool(env.get("LLM_REQUIRE_KNOWN_COST"), default=True)
        assumed_unknown = _parse_float(env.get("LLM_ASSUMED_UNKNOWN_USD"), default=0.25)

        return cls(
            allow_paid_usage=allow_paid,
            max_usd_per_run=max_run,
            max_usd_per_day=max_day,
            require_known_cost=require_known,
            assumed_unknown_usd=assumed_unknown,
        )


def _lookup_tier(provider: str) -> ProviderTier:
    """Resolve o tier pelo ProviderProfile quando o chamador nao informa.

    Fail-closed: provider desconhecido e tratado como PAID, para que um nome
    novo nunca passe por engano como gratuito.
    """
    from src.infrastructure.ai.routing.profiles import ProviderTier, load_profiles

    profiles = load_profiles()
    for kind in ("text", "vision", "image"):
        profile = profiles.get((provider, kind))
        if profile is not None:
            return profile.tier
    return ProviderTier.PAID


@dataclass(slots=True)
class LLMBudgetGuard:
    """Guards LLM API calls against budget exhaustion.

    Costs are never hardcoded: a cost is only known when discovered from
    usage metadata. Unknown costs require explicit per-run authorization
    (via require_known_cost=False in policy).

    Lifecycle: initialize_run() resets the ledger/spent for each new workflow run.
    """

    policy: LLMBudgetPolicy
    spent_run: float = 0.0
    spent_day: float = 0.0
    ledger: list[dict] = field(default_factory=list)

    def initialize_run(self, *, day_spent: float = 0.0) -> None:
        """Reset guard state for a new workflow run.

        Clears accumulated spend from the prior run and ledger, but preserves
        the policy. Use day_spent to restore accumulated spend from earlier
        runs in the same calendar day (e.g., loaded from database).

        Args:
            day_spent: Accumulated spend from earlier runs today (default 0.0).
        """
        self.spent_run = 0.0
        self.spent_day = day_spent
        self.ledger.clear()
        logger.info("llm_guard_initialized", day_spent=day_spent)

    def authorize(
        self,
        *,
        task: str,
        provider: str,
        estimated_usd: float | None,
        tier: ProviderTier | None = None,
    ) -> None:
        """Raise unless an LLM call to ``provider`` for ``task`` may proceed.

        Checks:
        1. If provider is PAID and allow_paid_usage=False → raise ApprovalRequired
        2. If estimated_usd is None and require_known_cost=True (and provider is PAID) → raise ApprovalRequired
        3. If estimated_usd + spent_run > max_usd_per_run → raise Exhausted
        4. If estimated_usd + spent_day > max_usd_per_day → raise Exhausted
        5. FREE/LOCAL providers always pass (but still get recorded in ledger)

        Args:
            task: Description of the task (e.g., "generate_seo_tags").
            provider: Provider name (e.g., "anthropic", "openai", "local").
            estimated_usd: Estimated cost in USD, or None if unknown.

        Raises:
            LLMBudgetApprovalRequiredError: Policy blocks this call.
            LLMBudgetExhaustedError: Budget limit would be exceeded.
        """
        from src.infrastructure.ai.routing.profiles import ProviderTier

        # O tier vem do ProviderProfile. Adivinhar pelo nome ("tudo que nao e
        # local e pago") bloquearia o Gemini free-tier junto com os pagos e
        # deixaria o pipeline sem nenhum fallback gratuito.
        resolved_tier = tier if tier is not None else _lookup_tier(provider)
        is_paid = resolved_tier is ProviderTier.PAID

        if is_paid and not self.policy.allow_paid_usage:
            raise LLMBudgetApprovalRequiredError(
                f"Paid LLM provider '{provider}' for task '{task}' requires approval "
                "(LLM_ALLOW_PAID_USAGE=false); re-run with LLM_ALLOW_PAID_USAGE=true "
                "to authorize this execution"
            )

        # FREE/LOCAL nao consomem orcamento em dinheiro.
        if not is_paid:
            return

        # Custo desconhecido: ou bloqueia, ou debita um valor assumido nao-zero.
        # Jamais retorna sem debitar -- esse caminho e o vazamento do vidIQ.
        if estimated_usd is None:
            if self.policy.require_known_cost:
                raise LLMBudgetApprovalRequiredError(
                    f"Cost of LLM call '{task}' on provider '{provider}' is UNKNOWN "
                    "and policy requires a known cost"
                )
            estimated_usd = self.policy.assumed_unknown_usd
            logger.warning(
                "llm_cost_unknown_charged_assumed",
                task=task,
                provider=provider,
                assumed_usd=estimated_usd,
            )

        # Check per-run budget
        if self.spent_run + estimated_usd > self.policy.max_usd_per_run:
            raise LLMBudgetExhaustedError(
                f"LLM call '{task}' cost ${estimated_usd:.4f} would exceed "
                f"LLM_MAX_USD_PER_RUN=${self.policy.max_usd_per_run:.2f} "
                f"(spent ${self.spent_run:.4f})"
            )

        # Check daily budget
        if self.spent_day + estimated_usd > self.policy.max_usd_per_day:
            raise LLMBudgetExhaustedError(
                f"LLM call '{task}' cost ${estimated_usd:.4f} would exceed "
                f"LLM_MAX_USD_PER_DAY=${self.policy.max_usd_per_day:.2f} "
                f"(spent today ${self.spent_day:.4f})"
            )

    def record(
        self, *, task: str, provider: str, model: str, usage: dict, usd: float | None
    ) -> None:
        """Record a completed LLM call.

        Args:
            task: Description of the task.
            provider: Provider name.
            model: Model identifier (e.g., "claude-3-opus-20240229").
            usage: Usage dict from provider (e.g., {"input_tokens": 100, "output_tokens": 50}).
            usd: Actual cost in USD, or None if unknown or free.
        """
        from src.infrastructure.ai.routing.profiles import ProviderTier

        # Custo desconhecido num provider PAID debita o valor assumido. Tratar
        # None como zero aqui reabriria o vazamento: authorize() autorizaria
        # para sempre porque spent_run nunca sairia de zero.
        charged = usd
        cost_assumed = False
        if charged is None and _lookup_tier(provider) is ProviderTier.PAID:
            charged = self.policy.assumed_unknown_usd
            cost_assumed = True

        entry = {
            "task": task,
            "provider": provider,
            "model": model,
            "usage": usage,
            "usd": usd,
            "charged_usd": charged,
            "cost_assumed": cost_assumed,
        }
        self.ledger.append(entry)
        if charged is not None:
            self.spent_run += charged
            self.spent_day += charged
        logger.info(
            "llm_call_recorded",
            task=task,
            provider=provider,
            model=model,
            usage=usage,
            usd=usd,
            charged_usd=charged,
            cost_assumed=cost_assumed,
            spent_run=self.spent_run,
            spent_day=self.spent_day,
        )

    def refund(self, *, task: str, usd: float | None) -> None:
        """Record a provider refund and release the committed budget.

        Args:
            task: Description of the original task.
            usd: Refunded amount in USD, or None if unknown.
        """
        entry = {
            "task": task,
            "usd": usd,
            "source": "provider_refund",
        }
        self.ledger.append(entry)
        if usd is not None:
            self.spent_run = max(0.0, self.spent_run - usd)
            self.spent_day = max(0.0, self.spent_day - usd)
        logger.info(
            "llm_call_refunded",
            task=task,
            usd=usd,
            spent_run=self.spent_run,
            spent_day=self.spent_day,
        )


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Parse boolean from env, return default if invalid or missing."""
    if value is None or value == "":
        return default
    return value.lower() in ("true", "1", "yes")


def _parse_float(value: str | None, default: float = 0.0) -> float:
    """Parse float from env, return default if invalid or missing."""
    if value is None or value == "":
        return default
    try:
        return float(value)
    except ValueError:
        return default
