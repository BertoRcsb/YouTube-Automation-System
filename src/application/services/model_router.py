"""High-level model routing for capability-vs-cost trade-off decisions.

This module provides a simple router that decides whether to use the "most capable"
model (for critical Master decisions) or the "cheapest appropriate" model (for
delegated subagent tasks), with automatic escalation from cheap to capable when
a delegated task fails validation.

Note: This router is task-specific and does not integrate with the full provider
profile system in src/infrastructure/ai/routing/profiles.py. The profiles module
tracks multi-provider registries with cost/quality/rate-limit metadata across the
entire infrastructure. ModelRouter instead operates at the application layer,
managing a simple 2-model trade-off for a specific workflow decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


DecisionKind = Literal["critical", "delegated"]
"""Decision type: "critical" = Master decision (high stakes), "delegated" = subagent task."""


@dataclass(slots=True)
class ModelRouter:
    """Routes LLM model selection based on decision kind and escalation status.

    Critical decisions (OwnerOrder approvals, Shorts strength classification,
    publication go/no-go) always use the most capable model. Delegated tasks
    (research, formatting, metadata generation) use the cheapest appropriate
    model by default, but automatically escalate to the capable model if
    validation fails.

    Attributes:
        capable_model_id: Model ID for critical decisions (e.g., "claude-opus").
        cheap_model_id: Model ID for delegated tasks (e.g., "claude-haiku").
        escalation_log: List of escalation records (task_id, reason, from_model, to_model).
    """

    capable_model_id: str
    cheap_model_id: str
    escalation_log: list[dict] = field(default_factory=list)

    def choose_model(
        self,
        decision_kind: DecisionKind,
        escalate: bool = False,
    ) -> str:
        """Select which model to use for a given decision.

        Args:
            decision_kind: "critical" for Master decisions, "delegated" for subagent tasks.
            escalate: If True and decision_kind is "delegated", escalate from cheap to capable.

        Returns:
            Model ID to use: capable_model_id for critical or escalated delegated,
            cheap_model_id for delegated without escalation.
        """
        if decision_kind == "critical":
            return self.capable_model_id

        # delegated: use cheap unless escalating
        if escalate:
            return self.capable_model_id
        return self.cheap_model_id

    def record_escalation(self, task_id: str, reason: str) -> None:
        """Record a model escalation for audit/diagnostics.

        Logs the escalation from cheap_model_id to capable_model_id when a
        delegated task fails validation. No I/O or network calls.

        Args:
            task_id: Unique identifier for the task being escalated.
            reason: Human-readable explanation (e.g., "validation_failed: invalid_json").
        """
        entry = {
            "task_id": task_id,
            "reason": reason,
            "from_model": self.cheap_model_id,
            "to_model": self.capable_model_id,
        }
        self.escalation_log.append(entry)
