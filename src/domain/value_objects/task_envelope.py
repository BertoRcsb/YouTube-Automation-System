"""
TaskEnvelope and TaskResult contracts for Master-to-subagent delegation.

Core principle: Only the Master writes accepted results to workflow state.
This module provides validation only — no IO or state side effects.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4


class TaskContractError(ValueError):
    """Raised when task envelope and result contract is violated."""

    pass


@dataclass(frozen=True)
class TaskEnvelope:
    """
    Input specification for delegating work to a subagent.

    Attributes:
        capability_required: Required capability (e.g., "research", "metadata_generation").
        cost_ceiling: Maximum acceptable cost in abstract units. Must be > 0.
        output_schema_name: Logical name of expected output schema.
        task_id: Unique identifier, auto-generated if not provided.
        evidence_refs: Tuple of evidence IDs/references, not raw content.
        created_at: UTC, timezone-aware timestamp.
    """

    capability_required: str = field()
    cost_ceiling: float = field()
    output_schema_name: str = field()
    task_id: str = field(default_factory=lambda: str(uuid4()))
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self):
        """Validate constraints."""
        if self.cost_ceiling <= 0:
            raise ValueError("cost_ceiling must be > 0")


@dataclass(frozen=True)
class TaskResult:
    """
    Output from a delegated task, ready for validation by Master.

    Attributes:
        task_id: Must match the envelope task_id.
        status: Result classification ("accepted", "rejected", or "escalated").
        payload: Output data if status is "accepted"; None otherwise.
        model_used: Name/ID of the model that produced this result.
        cost_incurred: Actual cost. Must be >= 0.
        validator_notes: Human-readable validation or rejection reason.
    """

    task_id: str = field()
    status: Literal["accepted", "rejected", "escalated"] = field()
    payload: Mapping[str, Any] | None = field()
    model_used: str = field()
    cost_incurred: float = field()
    validator_notes: str = field(default="")

    def __post_init__(self):
        """Validate constraints."""
        if self.cost_incurred < 0:
            raise ValueError("cost_incurred must be >= 0")


def validate_task_result(
    envelope: TaskEnvelope,
    result: TaskResult,
    schema_validators: Mapping[str, Callable[[Mapping[str, Any]], bool]],
) -> TaskResult:
    """
    Validate a task result against its envelope specification.

    Performs contract checks: task ID match, cost ceiling, and schema validation.
    Returns a TaskResult with status and notes; does NOT write to state.

    Args:
        envelope: The task specification.
        result: The subagent's output.
        schema_validators: Mapping of schema_name -> callable validator.

    Returns:
        TaskResult: Either the original result (if valid and accepted) or a new
        TaskResult with status="rejected" and explanatory notes.

    Raises:
        TaskContractError: If task_id does not match (contract violation).
    """
    # Task ID mismatch is a contract violation
    if result.task_id != envelope.task_id:
        raise TaskContractError(
            f"Task ID mismatch: envelope {envelope.task_id} != result {result.task_id}"
        )

    # Cost overrun: reject silently (expected path, not an exception)
    if result.cost_incurred > envelope.cost_ceiling:
        return TaskResult(
            task_id=result.task_id,
            status="rejected",
            payload=None,
            validator_notes=f"Cost overrun: {result.cost_incurred} > ceiling {envelope.cost_ceiling}",
            model_used=result.model_used,
            cost_incurred=result.cost_incurred,
        )

    # Schema validation only applies to accepted results
    if result.status == "accepted":
        validator = schema_validators.get(envelope.output_schema_name)
        if validator is None:
            return TaskResult(
                task_id=result.task_id,
                status="rejected",
                payload=None,
                validator_notes=f"Schema validator not found: {envelope.output_schema_name}",
                model_used=result.model_used,
                cost_incurred=result.cost_incurred,
            )

        if result.payload is None or not validator(result.payload):
            return TaskResult(
                task_id=result.task_id,
                status="rejected",
                payload=None,
                validator_notes=f"Schema validation failed for {envelope.output_schema_name}",
                model_used=result.model_used,
                cost_incurred=result.cost_incurred,
            )

    # All checks passed; return result unchanged
    return result
