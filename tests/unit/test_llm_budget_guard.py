"""Tests for LLM budget guard and policy."""

import pytest

from src.infrastructure.ai.routing.budget_guard import (
    LLMBudgetApprovalRequiredError,
    LLMBudgetExhaustedError,
    LLMBudgetGuard,
    LLMBudgetPolicy,
)


class TestLLMBudgetPolicy:
    """Test LLMBudgetPolicy creation and environment loading."""

    def test_default_policy_closed(self):
        """Default policy should have paid usage disabled."""
        policy = LLMBudgetPolicy()
        assert policy.allow_paid_usage is False
        assert policy.require_known_cost is True
        assert policy.max_usd_per_run == 2.00
        assert policy.max_usd_per_day == 10.00

    def test_from_env_all_false(self):
        """Load policy from env with all restrictions disabled."""
        env = {
            "LLM_ALLOW_PAID_USAGE": "false",
            "LLM_REQUIRE_KNOWN_COST": "false",
        }
        policy = LLMBudgetPolicy.from_env(env)
        assert policy.allow_paid_usage is False
        assert policy.require_known_cost is False

    def test_from_env_enable_paid(self):
        """Load policy enabling paid usage."""
        env = {
            "LLM_ALLOW_PAID_USAGE": "true",
            "LLM_MAX_USD_PER_RUN": "5.0",
            "LLM_MAX_USD_PER_DAY": "20.0",
        }
        policy = LLMBudgetPolicy.from_env(env)
        assert policy.allow_paid_usage is True
        assert policy.max_usd_per_run == 5.0
        assert policy.max_usd_per_day == 20.0

    def test_from_env_defaults(self):
        """Load policy with empty env uses defaults."""
        policy = LLMBudgetPolicy.from_env({})
        assert policy.allow_paid_usage is False
        assert policy.max_usd_per_run == 2.00
        assert policy.max_usd_per_day == 10.00


class TestLLMBudgetGuard:
    """Test LLMBudgetGuard logic."""

    def test_guard_initialize_run(self):
        """Initialize run should reset spent_run but preserve day_spent."""
        policy = LLMBudgetPolicy()
        guard = LLMBudgetGuard(policy=policy, spent_run=5.0, spent_day=10.0)

        guard.initialize_run(day_spent=7.5)
        assert guard.spent_run == 0.0
        assert guard.spent_day == 7.5
        assert len(guard.ledger) == 0

    def test_authorize_paid_provider_blocked_by_default(self):
        """Paid provider should be blocked when allow_paid_usage=False."""
        policy = LLMBudgetPolicy(allow_paid_usage=False)
        guard = LLMBudgetGuard(policy=policy)

        with pytest.raises(LLMBudgetApprovalRequiredError) as exc_info:
            guard.authorize(task="test_task", provider="anthropic", estimated_usd=0.01)
        assert exc_info.value.blocker == "LLM_PAID_USAGE_APPROVAL_REQUIRED"

    def test_authorize_paid_provider_allowed(self):
        """Paid provider should succeed when allow_paid_usage=True."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, max_usd_per_run=10.0)
        guard = LLMBudgetGuard(policy=policy)

        # Should not raise
        guard.authorize(task="test_task", provider="anthropic", estimated_usd=0.01)

    def test_authorize_unknown_cost_blocked_by_default(self):
        """Unknown cost should be blocked when require_known_cost=True."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, require_known_cost=True)
        guard = LLMBudgetGuard(policy=policy)

        with pytest.raises(LLMBudgetApprovalRequiredError) as exc_info:
            guard.authorize(task="test_task", provider="anthropic", estimated_usd=None)
        assert exc_info.value.blocker == "LLM_PAID_USAGE_APPROVAL_REQUIRED"

    def test_authorize_unknown_cost_allowed(self):
        """Unknown cost should pass when require_known_cost=False."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, require_known_cost=False)
        guard = LLMBudgetGuard(policy=policy)

        # Should not raise
        guard.authorize(task="test_task", provider="anthropic", estimated_usd=None)

    def test_authorize_exceeds_per_run_budget(self):
        """Cost exceeding max_usd_per_run should be rejected."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, max_usd_per_run=1.0)
        guard = LLMBudgetGuard(policy=policy, spent_run=0.7)

        with pytest.raises(LLMBudgetExhaustedError) as exc_info:
            guard.authorize(task="test_task", provider="anthropic", estimated_usd=0.5)
        assert exc_info.value.blocker == "LLM_BUDGET_EXHAUSTED"

    def test_authorize_exceeds_daily_budget(self):
        """Cost exceeding max_usd_per_day should be rejected."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, max_usd_per_day=5.0)
        guard = LLMBudgetGuard(policy=policy, spent_day=4.7)

        with pytest.raises(LLMBudgetExhaustedError) as exc_info:
            guard.authorize(task="test_task", provider="anthropic", estimated_usd=0.5)
        assert exc_info.value.blocker == "LLM_BUDGET_EXHAUSTED"

    def test_authorize_local_provider_always_succeeds(self):
        """Local provider should always be authorized."""
        policy = LLMBudgetPolicy(allow_paid_usage=False)
        guard = LLMBudgetGuard(policy=policy)

        # Should not raise even with allow_paid_usage=False and unknown cost
        guard.authorize(task="test_task", provider="local", estimated_usd=None)

    def test_record_call_with_cost(self):
        """Recording a call with cost should accumulate spent."""
        policy = LLMBudgetPolicy()
        guard = LLMBudgetGuard(policy=policy)

        guard.record(
            task="test_task",
            provider="anthropic",
            model="claude-3-opus",
            usage={"input_tokens": 100, "output_tokens": 50},
            usd=0.05,
        )

        assert guard.spent_run == 0.05
        assert guard.spent_day == 0.05
        assert len(guard.ledger) == 1
        assert guard.ledger[0]["task"] == "test_task"
        assert guard.ledger[0]["usd"] == 0.05

    def test_record_call_unknown_cost(self):
        """Recording a call with unknown cost should not accumulate."""
        policy = LLMBudgetPolicy()
        guard = LLMBudgetGuard(policy=policy)

        guard.record(
            task="test_task",
            provider="local",
            model="local-model",
            usage={},
            usd=None,
        )

        assert guard.spent_run == 0.0
        assert guard.spent_day == 0.0
        assert len(guard.ledger) == 1
        assert guard.ledger[0]["usd"] is None

    def test_refund_restores_budget(self):
        """Refunding should reduce spent and record in ledger."""
        policy = LLMBudgetPolicy()
        guard = LLMBudgetGuard(policy=policy, spent_run=1.0, spent_day=2.0)

        guard.refund(task="test_task", usd=0.5)

        assert guard.spent_run == 0.5
        assert guard.spent_day == 1.5
        assert len(guard.ledger) == 1
        assert guard.ledger[0]["source"] == "provider_refund"

    def test_refund_prevents_negative_balance(self):
        """Refunding more than spent should not go below zero."""
        policy = LLMBudgetPolicy()
        guard = LLMBudgetGuard(policy=policy, spent_run=0.2, spent_day=0.3)

        guard.refund(task="test_task", usd=1.0)

        assert guard.spent_run == 0.0
        assert guard.spent_day == 0.0

    def test_full_workflow(self):
        """Test full authorization, recording, and refund workflow."""
        policy = LLMBudgetPolicy(allow_paid_usage=True, max_usd_per_run=5.0)
        guard = LLMBudgetGuard(policy=policy)
        guard.initialize_run()

        # Authorize first call
        guard.authorize(task="task1", provider="anthropic", estimated_usd=0.02)

        # Record it
        guard.record(
            task="task1",
            provider="anthropic",
            model="claude-3",
            usage={"input": 50, "output": 20},
            usd=0.02,
        )
        assert pytest.approx(guard.spent_run, abs=1e-6) == 0.02

        # Authorize second call
        guard.authorize(task="task2", provider="anthropic", estimated_usd=0.03)
        guard.record(
            task="task2",
            provider="anthropic",
            model="claude-3",
            usage={"input": 75, "output": 30},
            usd=0.03,
        )
        assert pytest.approx(guard.spent_run, abs=1e-6) == 0.05

        # Refund first
        guard.refund(task="task1", usd=0.02)
        assert pytest.approx(guard.spent_run, abs=1e-6) == 0.03


class TestUnknownCostNeverLeaks:
    """Custo desconhecido jamais pode passar sem debitar o orcamento.

    Regressao: o CreditBudgetGuard do vidIQ tinha exatamente esse buraco --
    cost=None com require_known_cost=False logava e retornava sem registrar,
    permitindo gasto ilimitado desde que o servidor nunca informasse o preco.
    """

    def test_unknown_cost_blocked_when_required(self):
        guard = LLMBudgetGuard(
            policy=LLMBudgetPolicy(allow_paid_usage=True, require_known_cost=True)
        )
        with pytest.raises(LLMBudgetApprovalRequiredError):
            guard.authorize(task="t", provider="anthropic", estimated_usd=None)

    def test_unknown_cost_charges_assumed_amount_when_not_required(self):
        guard = LLMBudgetGuard(
            policy=LLMBudgetPolicy(
                allow_paid_usage=True,
                require_known_cost=False,
                max_usd_per_run=1.00,
                assumed_unknown_usd=0.40,
            )
        )
        # Tres chamadas de custo desconhecido a 0.40 estouram o teto de 1.00.
        guard.authorize(task="t", provider="anthropic", estimated_usd=None)
        guard.record(task="t", provider="anthropic", model="m", usage={}, usd=None)
        guard.authorize(task="t", provider="anthropic", estimated_usd=None)
        guard.record(task="t", provider="anthropic", model="m", usage={}, usd=None)
        with pytest.raises(LLMBudgetExhaustedError):
            guard.authorize(task="t", provider="anthropic", estimated_usd=None)

    def test_assumed_unknown_cost_is_never_zero(self):
        assert LLMBudgetPolicy().assumed_unknown_usd > 0.0


class TestTierComesFromProfileNotName:
    """O tier vem do ProviderProfile, nunca de heuristica sobre o nome.

    Adivinhar "tudo que nao se chama local e pago" bloquearia o Gemini
    free-tier junto com os pagos, deixando o pipeline sem fallback gratuito --
    que e justamente o papel dele no roteamento qualidade-primeiro.
    """

    def test_free_tier_provider_passes_with_paid_usage_disabled(self):
        from src.infrastructure.ai.routing.profiles import ProviderTier

        guard = LLMBudgetGuard(policy=LLMBudgetPolicy(allow_paid_usage=False))
        guard.authorize(
            task="t", provider="gemini", estimated_usd=None, tier=ProviderTier.FREE
        )

    def test_paid_tier_provider_blocked_with_paid_usage_disabled(self):
        from src.infrastructure.ai.routing.profiles import ProviderTier

        guard = LLMBudgetGuard(policy=LLMBudgetPolicy(allow_paid_usage=False))
        with pytest.raises(LLMBudgetApprovalRequiredError):
            guard.authorize(
                task="t", provider="anthropic", estimated_usd=0.01, tier=ProviderTier.PAID
            )

    def test_gemini_resolves_to_free_without_explicit_tier(self):
        guard = LLMBudgetGuard(policy=LLMBudgetPolicy(allow_paid_usage=False))
        guard.authorize(task="t", provider="gemini", estimated_usd=None)

    def test_unknown_provider_is_treated_as_paid(self):
        guard = LLMBudgetGuard(policy=LLMBudgetPolicy(allow_paid_usage=False))
        with pytest.raises(LLMBudgetApprovalRequiredError):
            guard.authorize(task="t", provider="algum-provider-novo", estimated_usd=0.01)
