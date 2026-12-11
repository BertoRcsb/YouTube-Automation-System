"""Master orchestrator (T02): the single authority that may delegate work to
cheap subagents, validate their results, and authorize state/remote mutation.

This is intentionally minimal. It composes four contracts built independently
in T02 (`OwnerOrder`, `TaskEnvelope`/`TaskResult`, `ModelRouter`, the write
barrier) into one entrypoint, per the plan's invariant: "Permitir que somente
o Master altere workflow, memória ou estado remoto."

Legacy entrypoints (CLI commands, one-off scripts) are NOT migrated here yet —
that is T10. This module only establishes the Master's own authorized path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.model_router import DecisionKind, ModelRouter
from src.application.services.write_barrier import (
    MasterAuthorization,
    require_master_authorization,
)
from src.domain.value_objects.owner_order import OwnerOrder, normalize_and_hash
from src.domain.value_objects.task_envelope import (
    TaskEnvelope,
    TaskResult,
    validate_task_result,
)


class OrderAlreadyConsumedError(RuntimeError):
    """Raised when a one-time OwnerOrder (`next_live_once`) is reused."""


@dataclass
class MasterOrchestrator:
    """Single Master instance owning one active `OwnerOrder` at a time.

    Not thread-safe by design: one Master, one in-flight order, matching the
    plan's rule that a single exact order authorizes one delimited execution.
    """

    model_router: ModelRouter
    order_ledger: OrderLedger = field(default_factory=OrderLedger)
    schema_validators: Mapping[str, Callable[[Mapping[str, Any]], bool]] = field(
        default_factory=dict
    )
    _active_order_hash: str | None = field(default=None, init=False, repr=False)
    _consumed_next_live_once: bool = field(default=False, init=False, repr=False)

    def accept_order(self, order: OwnerOrder, *, order_id: str) -> MasterAuthorization:
        """Accept an already registered owner order and retrieve its token.

        This method cannot create or register authorization. The supplied
        order must match the persisted OrderLedger record, and its reviewed
        package must still pass the ledger's integrity check. A
        `next_live_once` order can only be accepted once per orchestrator.
        """
        if order.is_next_live_once() and self._consumed_next_live_once:
            raise OrderAlreadyConsumedError(
                "next_live_once order already consumed by this Master"
            )

        _, order_hash = normalize_and_hash(order)
        record, _ = self.order_ledger.load_package(order_id)
        if record["owner_order_hash"] != order_hash:
            raise OrderLedgerError(
                f"order {order_id} does not match the persisted owner order"
            )
        authorization = self.order_ledger.authorization_for(order_id)
        operation_by_owner_operation = {
            "metadata": "update_metadata",
            "thumbnail": "set_thumbnail",
            "publish": "upload_private",
            "schedule": "schedule_publish",
        }
        ledger_operation = next(
            (
                operation_by_owner_operation[operation]
                for operation in order.operations
                if operation in operation_by_owner_operation
            ),
            None,
        )
        if ledger_operation is None:
            raise OrderLedgerError(
                f"order {order_id} has no operation recognized by OrderLedger"
            )
        self.order_ledger.check(
            authorization, channel_id=order.channel_id, operation=ledger_operation
        )
        self._active_order_hash = order_hash
        if order.is_next_live_once():
            self._consumed_next_live_once = True
        return authorization

    def model_for(self, decision_kind: DecisionKind, escalate: bool = False) -> str:
        """Delegate to the ModelRouter for which model to use."""
        return self.model_router.choose_model(decision_kind, escalate=escalate)

    def validate_subagent_result(
        self, envelope: TaskEnvelope, result: TaskResult
    ) -> TaskResult:
        """Validate a subagent's TaskResult against its TaskEnvelope.

        Escalates (logs) automatically when the result is rejected, matching
        the plan's rule: subagentes "serão escalados se a validação falhar."
        """
        validated = validate_task_result(envelope, result, self.schema_validators)
        if validated.status == "rejected":
            self.model_router.record_escalation(
                task_id=envelope.task_id, reason=validated.validator_notes
            )
        return validated

    @require_master_authorization
    def commit_accepted_result(
        self,
        *,
        authorization: MasterAuthorization,
        result: TaskResult,
        state_sink: Callable[[TaskResult], None],
    ) -> None:
        """Write an accepted TaskResult to workflow state.

        This is the ONLY place state mutation happens, and it is gated by
        `@require_master_authorization`: it refuses to run without a valid
        `MasterAuthorization` retrieved from the persisted `OrderLedger` by
        `accept_order`.
        """
        if result.status != "accepted":
            raise ValueError("only accepted results may be committed to state")
        if authorization.owner_order_hash != self._active_order_hash:
            raise OrderAlreadyConsumedError(
                "authorization does not match the active OwnerOrder"
            )
        state_sink(result)
