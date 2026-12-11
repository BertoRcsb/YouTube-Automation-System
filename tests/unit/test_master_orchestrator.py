from datetime import UTC, datetime
import hashlib
import json

import pytest

from src.application.services.master_orchestrator import (
    MasterOrchestrator,
    OrderAlreadyConsumedError,
)
from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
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


def _registered_master(tmp_path, order: OwnerOrder, order_id: str = "order-1"):
    ledger = OrderLedger(root=tmp_path / "orders")
    package = tmp_path / f"{order_id}.json"
    package.write_text(json.dumps({"reviewed": True}), encoding="utf-8")
    ledger.register(
        order_id,
        order,
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    return MasterOrchestrator(model_router=_router(), order_ledger=ledger)


def test_accept_order_retrieves_authorization_from_registered_order(tmp_path) -> None:
    order = _order()
    master = _registered_master(tmp_path, order)
    auth = master.accept_order(order, order_id="order-1")
    assert auth.owner_order_hash


def test_accept_order_rejects_an_order_without_a_ledger_record(tmp_path) -> None:
    master = MasterOrchestrator(
        model_router=_router(), order_ledger=OrderLedger(root=tmp_path / "orders")
    )
    with pytest.raises(OrderLedgerError, match="order not found"):
        master.accept_order(_order(), order_id="missing")


def test_next_live_once_order_cannot_be_consumed_twice(tmp_path) -> None:
    order = _order()
    master = _registered_master(tmp_path, order)
    master.accept_order(order, order_id="order-1")
    with pytest.raises(OrderAlreadyConsumedError):
        master.accept_order(order, order_id="order-1")


def test_specific_target_orders_can_be_accepted_repeatedly(tmp_path) -> None:
    first = _order(target="video123")
    second = _order(target="video123")
    master = _registered_master(tmp_path, first, "order-1")
    package = tmp_path / "order-2.json"
    package.write_text(json.dumps({"reviewed": True}), encoding="utf-8")
    master.order_ledger.register(
        "order-2", second, package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    master.accept_order(first, order_id="order-1")
    master.accept_order(second, order_id="order-2")


def test_accept_order_rejects_order_mismatch(tmp_path) -> None:
    registered = _order(target="video123")
    master = _registered_master(tmp_path, registered)
    with pytest.raises(OrderLedgerError, match="does not match the persisted owner order"):
        master.accept_order(_order(target="video999"), order_id="order-1")


def test_accept_order_rejects_finalized_ledger_order(tmp_path) -> None:
    order = _order()
    master = _registered_master(tmp_path, order)
    master.order_ledger.finalize("order-1")
    with pytest.raises(OrderLedgerError, match="already finalized"):
        master.accept_order(order, order_id="order-1")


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


def test_commit_accepted_result_requires_valid_authorization_for_active_order(tmp_path) -> None:
    order = _order()
    master = _registered_master(tmp_path, order)
    auth = master.accept_order(order, order_id="order-1")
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


def test_commit_accepted_result_rejects_missing_authorization(tmp_path) -> None:
    order = _order()
    master = _registered_master(tmp_path, order)
    master.accept_order(order, order_id="order-1")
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


def test_commit_accepted_result_rejects_authorization_from_superseded_order(tmp_path) -> None:
    first = _order(target="video123")
    second = _order(target="video123")
    master = _registered_master(tmp_path, first, "order-1")
    package = tmp_path / "order-2.json"
    package.write_text(json.dumps({"reviewed": True}), encoding="utf-8")
    master.order_ledger.register(
        "order-2", second, package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    auth = master.accept_order(first, order_id="order-1")
    master.accept_order(second, order_id="order-2")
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
