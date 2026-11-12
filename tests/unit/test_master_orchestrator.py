from datetime import UTC, datetime

import pytest

from src.application.services.master_orchestrator import (
    MasterOrchestrator,
    OrderAlreadyConsumedError,
)
from src.application.services.model_router import ModelRouter
from src.application.services.write_barrier import WriteBarrierViolation
from src.domain.value_objects.owner_order import OwnerOrder
from src.domain.value_objects.task_envelope import TaskEnvelope, TaskResult


def _order(target: str = "next_live_once") -> OwnerOrder:
    return OwnerOrder(
        channel_id="UC_test",
        target=target,
        operations=frozenset({"research", "metadata", "publish"}),
        selection_policy="all_strong",
        schedule_slots=("12:00", "17:00", "19:30"),
        cost_policy="standard",
        algorithm_versions={"short_candidate": "v1"},
        issued_at=datetime.now(UTC),
    )


def _router() -> ModelRouter:
    return ModelRouter(capable_model_id="capable", cheap_model_id="cheap")


def test_accept_order_issues_authorization_bound_to_order_hash() -> None:
    master = MasterOrchestrator(model_router=_router())
    auth = master.accept_order(_order())
    assert auth.owner_order_hash


def test_next_live_once_order_cannot_be_consumed_twice() -> None:
    master = MasterOrchestrator(model_router=_router())
    master.accept_order(_order())
    with pytest.raises(OrderAlreadyConsumedError):
        master.accept_order(_order())


def test_specific_target_order_can_be_accepted_repeatedly() -> None:
    master = MasterOrchestrator(model_router=_router())
    master.accept_order(_order(target="video123"))
    master.accept_order(_order(target="video123"))  # does not raise


def test_model_for_delegates_to_router() -> None:
    master = MasterOrchestrator(model_router=_router())
    assert master.model_for("critical") == "capable"
    assert master.model_for("delegated") == "cheap"
    assert master.model_for("delegated", escalate=True) == "capable"


def test_validate_subagent_result_records_escalation_on_rejection() -> None:
    router = _router()
    master = MasterOrchestrator(model_router=router)
    envelope = TaskEnvelope(
        capability_required="research", cost_ceiling=1.0, output_schema_name="unknown_schema"
    )
    result = TaskResult(
        task_id=envelope.task_id,
        status="accepted",
        payload={},
        model_used="cheap",
        cost_incurred=0.5,
    )
    validated = master.validate_subagent_result(envelope, result)
    assert validated.status == "rejected"
    assert len(router.escalation_log) == 1


def test_commit_accepted_result_requires_valid_authorization_for_active_order() -> None:
    master = MasterOrchestrator(model_router=_router())
    auth = master.accept_order(_order())
    envelope = TaskEnvelope(
        capability_required="metadata", cost_ceiling=1.0, output_schema_name="ok"
    )
    result = TaskResult(
        task_id=envelope.task_id,
        status="accepted",
        payload={"title": "x"},
        model_used="cheap",
        cost_incurred=0.1,
    )
    sink_calls: list[TaskResult] = []
    master.commit_accepted_result(
        authorization=auth, result=result, state_sink=sink_calls.append
    )
    assert sink_calls == [result]


def test_commit_accepted_result_rejects_missing_authorization() -> None:
    master = MasterOrchestrator(model_router=_router())
    master.accept_order(_order())
    envelope = TaskEnvelope(
        capability_required="metadata", cost_ceiling=1.0, output_schema_name="ok"
    )
    result = TaskResult(
        task_id=envelope.task_id,
        status="accepted",
        payload={},
        model_used="cheap",
        cost_incurred=0.1,
    )
    with pytest.raises(WriteBarrierViolation):
        master.commit_accepted_result(
            authorization=None,  # type: ignore[arg-type]
            result=result,
            state_sink=lambda _r: None,
        )


def test_commit_accepted_result_rejects_authorization_from_superseded_order() -> None:
    master = MasterOrchestrator(model_router=_router())
    auth = master.accept_order(_order(target="video123"))
    master.accept_order(_order(target="video123"))  # new accept, new hash context
    envelope = TaskEnvelope(
        capability_required="metadata", cost_ceiling=1.0, output_schema_name="ok"
    )
    result = TaskResult(
        task_id=envelope.task_id,
        status="accepted",
        payload={},
        model_used="cheap",
        cost_incurred=0.1,
    )
    with pytest.raises(OrderAlreadyConsumedError):
        master.commit_accepted_result(
            authorization=auth, result=result, state_sink=lambda _r: None
        )
