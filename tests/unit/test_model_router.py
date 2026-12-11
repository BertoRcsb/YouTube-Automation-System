"""Tests for ModelRouter: capability-vs-cost decision routing."""

from __future__ import annotations

import pytest

from src.application.services.model_router import ModelRouter


@pytest.fixture
def router():
    """Create a test router with fixed model IDs."""
    return ModelRouter(
        capable_model_id="claude-opus-20250514",
        cheap_model_id="claude-haiku-4-5-20251001",
    )


class TestChooseModelCriticalDecisions:
    """Critical decisions always use the capable model."""

    def test_critical_returns_capable_model(self, router: ModelRouter) -> None:
        """critical kind always returns capable_model_id."""
        model = router.choose_model("critical")
        assert model == "claude-opus-20250514"

    def test_critical_ignores_escalate_flag(self, router: ModelRouter) -> None:
        """critical with escalate=True still returns capable_model_id."""
        model = router.choose_model("critical", escalate=True)
        assert model == "claude-opus-20250514"

    def test_critical_ignores_escalate_false(self, router: ModelRouter) -> None:
        """critical with escalate=False still returns capable_model_id."""
        model = router.choose_model("critical", escalate=False)
        assert model == "claude-opus-20250514"


class TestChooseModelDelegatedTasks:
    """Delegated tasks use cheap model by default, escalate to capable on demand."""

    def test_delegated_without_escalate_returns_cheap_model(
        self, router: ModelRouter
    ) -> None:
        """delegated without escalate returns cheap_model_id."""
        model = router.choose_model("delegated")
        assert model == "claude-haiku-4-5-20251001"

    def test_delegated_explicit_escalate_false_returns_cheap_model(
        self, router: ModelRouter
    ) -> None:
        """delegated with escalate=False explicitly returns cheap_model_id."""
        model = router.choose_model("delegated", escalate=False)
        assert model == "claude-haiku-4-5-20251001"

    def test_delegated_with_escalate_true_returns_capable_model(
        self, router: ModelRouter
    ) -> None:
        """delegated with escalate=True returns capable_model_id."""
        model = router.choose_model("delegated", escalate=True)
        assert model == "claude-opus-20250514"


class TestRecordEscalation:
    """record_escalation accumulates escalation logs correctly."""

    def test_record_escalation_adds_entry_to_log(self, router: ModelRouter) -> None:
        """record_escalation appends a dict with all required fields."""
        router.record_escalation("task-001", "validation_failed: invalid_json")

        assert len(router.escalation_log) == 1
        entry = router.escalation_log[0]

        assert entry["task_id"] == "task-001"
        assert entry["reason"] == "validation_failed: invalid_json"
        assert entry["from_model"] == "claude-haiku-4-5-20251001"
        assert entry["to_model"] == "claude-opus-20250514"

    def test_multiple_escalations_accumulate(self, router: ModelRouter) -> None:
        """record_escalation supports multiple entries in the log."""
        router.record_escalation("task-001", "validation_failed: invalid_json")
        router.record_escalation("task-002", "timeout: retrying with capable model")
        router.record_escalation("task-003", "output_parsing_error")

        assert len(router.escalation_log) == 3

        # Verify first entry
        assert router.escalation_log[0]["task_id"] == "task-001"
        # Verify second entry
        assert router.escalation_log[1]["task_id"] == "task-002"
        # Verify third entry
        assert router.escalation_log[2]["task_id"] == "task-003"

    def test_escalation_log_uses_router_models(self, router: ModelRouter) -> None:
        """record_escalation always uses the router's configured models."""
        router2 = ModelRouter(
            capable_model_id="gpt-4-turbo-2024-04-09",
            cheap_model_id="gpt-4o-mini-2024-07-18",
        )
        router2.record_escalation("ext-task", "retry_needed")

        entry = router2.escalation_log[0]
        assert entry["from_model"] == "gpt-4o-mini-2024-07-18"
        assert entry["to_model"] == "gpt-4-turbo-2024-04-09"

    def test_escalation_log_initially_empty(self, router: ModelRouter) -> None:
        """escalation_log is empty immediately after construction."""
        assert router.escalation_log == []
        assert len(router.escalation_log) == 0


class TestDecisionKindVariations:
    """Verify all decision kind variations work as specified."""

    def test_critical_vs_delegated_consistency(self, router: ModelRouter) -> None:
        """Verify critical and delegated choices are consistent across calls."""
        critical_1 = router.choose_model("critical")
        critical_2 = router.choose_model("critical")
        assert critical_1 == critical_2 == "claude-opus-20250514"

        delegated_1 = router.choose_model("delegated")
        delegated_2 = router.choose_model("delegated")
        assert delegated_1 == delegated_2 == "claude-haiku-4-5-20251001"

    def test_different_router_instances_are_independent(self) -> None:
        """Different ModelRouter instances maintain separate escalation logs."""
        router1 = ModelRouter("capable-1", "cheap-1")
        router2 = ModelRouter("capable-2", "cheap-2")

        router1.record_escalation("task-a", "reason-a")
        router2.record_escalation("task-b", "reason-b")

        assert len(router1.escalation_log) == 1
        assert len(router2.escalation_log) == 1
        assert router1.escalation_log[0]["task_id"] == "task-a"
        assert router2.escalation_log[0]["task_id"] == "task-b"
