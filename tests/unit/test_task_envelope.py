"""Tests for TaskEnvelope and TaskResult contracts."""

import pytest
from datetime import datetime, timezone
from uuid import UUID

from src.domain.value_objects.task_envelope import (
    TaskContractError,
    TaskEnvelope,
    TaskResult,
    validate_task_result,
)


class TestTaskEnvelopeCreation:
    """Test valid TaskEnvelope creation and validation."""

    def test_create_with_all_fields(self):
        """TaskEnvelope with explicit fields should be created successfully."""
        env = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
            evidence_refs=("ref1", "ref2"),
        )
        assert env.task_id == "task-001"
        assert env.capability_required == "research"
        assert env.cost_ceiling == 100.0
        assert env.evidence_refs == ("ref1", "ref2")
        assert env.output_schema_name == "ObservedValueList"

    def test_task_id_auto_generated(self):
        """TaskEnvelope without task_id should auto-generate a UUID."""
        env = TaskEnvelope(
            capability_required="metadata_generation",
            cost_ceiling=50.0,
            output_schema_name="MetadataResult",
        )
        assert env.task_id is not None
        # Verify it looks like a UUID
        UUID(env.task_id)

    def test_created_at_auto_set_utc(self):
        """TaskEnvelope.created_at should default to now in UTC."""
        before = datetime.now(timezone.utc)
        env = TaskEnvelope(
            capability_required="thumbnail_fidelity_check",
            cost_ceiling=25.0,
            output_schema_name="ThumbnailValidation",
        )
        after = datetime.now(timezone.utc)
        assert before <= env.created_at <= after
        assert env.created_at.tzinfo == timezone.utc

    def test_evidence_refs_default_empty_tuple(self):
        """TaskEnvelope without evidence_refs should default to empty tuple."""
        env = TaskEnvelope(
            task_id="task-002",
            capability_required="analysis",
            cost_ceiling=75.0,
            output_schema_name="AnalysisResult",
        )
        assert env.evidence_refs == ()
        assert isinstance(env.evidence_refs, tuple)

    def test_frozen_dataclass(self):
        """TaskEnvelope should be frozen and immutable."""
        env = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="Result",
            task_id="task-003",
        )
        with pytest.raises(Exception):  # FrozenInstanceError
            env.task_id = "new-id"

    def test_cost_ceiling_validation_positive(self):
        """cost_ceiling must be positive; zero or negative should raise."""
        with pytest.raises(ValueError, match="cost_ceiling must be > 0"):
            TaskEnvelope(
                capability_required="research",
                cost_ceiling=0.0,
                output_schema_name="Result",
            )
        with pytest.raises(ValueError, match="cost_ceiling must be > 0"):
            TaskEnvelope(
                capability_required="research",
                cost_ceiling=-10.0,
                output_schema_name="Result",
            )


class TestTaskResultCreation:
    """Test valid TaskResult creation and validation."""

    def test_create_accepted_result(self):
        """TaskResult with accepted status and payload."""
        payload = {"value": 42, "unit": "views"}
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload=payload,
            model_used="claude-opus",
            cost_incurred=10.5,
        )
        assert result.task_id == "task-001"
        assert result.status == "accepted"
        assert result.payload == payload
        assert result.model_used == "claude-opus"
        assert result.cost_incurred == 10.5
        assert result.validator_notes == ""

    def test_create_rejected_result(self):
        """TaskResult with rejected status and notes."""
        result = TaskResult(
            task_id="task-002",
            status="rejected",
            payload=None,
            validator_notes="Data validation failed",
            model_used="claude-haiku",
            cost_incurred=2.0,
        )
        assert result.status == "rejected"
        assert result.payload is None
        assert result.validator_notes == "Data validation failed"

    def test_create_escalated_result(self):
        """TaskResult with escalated status."""
        result = TaskResult(
            task_id="task-003",
            status="escalated",
            payload=None,
            validator_notes="Requires human review",
            model_used="claude-sonnet",
            cost_incurred=5.0,
        )
        assert result.status == "escalated"

    def test_frozen_dataclass(self):
        """TaskResult should be frozen and immutable."""
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload={},
            model_used="model",
            cost_incurred=1.0,
        )
        with pytest.raises(Exception):  # FrozenInstanceError
            result.status = "rejected"

    def test_cost_incurred_validation_non_negative(self):
        """cost_incurred must be >= 0."""
        with pytest.raises(ValueError, match="cost_incurred must be >= 0"):
            TaskResult(
                task_id="task-001",
                status="accepted",
                payload={},
                model_used="model",
                cost_incurred=-1.0,
            )


class TestValidateTaskResult:
    """Test the validate_task_result function."""

    def test_task_id_mismatch_raises(self):
        """Mismatched task_id should raise TaskContractError."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="Result",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-999",  # Mismatch
            status="accepted",
            payload={},
            model_used="model",
            cost_incurred=10.0,
        )
        with pytest.raises(TaskContractError, match="Task ID mismatch"):
            validate_task_result(envelope, result, {})

    def test_cost_overrun_returns_rejected(self):
        """Cost overrun should return rejected status, not raise."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=10.0,
            output_schema_name="Result",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload={"data": "value"},
            model_used="model",
            cost_incurred=15.0,  # Over ceiling
        )
        validated = validate_task_result(envelope, result, {})
        assert validated.status == "rejected"
        assert validated.payload is None
        assert "Cost overrun" in validated.validator_notes
        assert "15.0" in validated.validator_notes
        assert "10.0" in validated.validator_notes

    def test_cost_at_ceiling_accepted(self):
        """Cost exactly at ceiling should be accepted."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=10.0,
            output_schema_name="Result",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload={"data": "value"},
            model_used="model",
            cost_incurred=10.0,  # Exactly at ceiling
        )

        def simple_validator(payload):
            return True

        validators = {"Result": simple_validator}
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "accepted"
        assert validated.payload == {"data": "value"}

    def test_missing_schema_validator_rejected(self):
        """Missing schema validator should return rejected."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload={"values": []},
            model_used="model",
            cost_incurred=10.0,
        )
        validators = {}  # No validators defined
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "rejected"
        assert validated.payload is None
        assert "Schema validator not found" in validated.validator_notes
        assert "ObservedValueList" in validated.validator_notes

    def test_schema_validator_returns_false_rejected(self):
        """Schema validator returning False should reject."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload={"invalid": "data"},
            model_used="model",
            cost_incurred=10.0,
        )

        def validator_always_false(payload):
            return False

        validators = {"ObservedValueList": validator_always_false}
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "rejected"
        assert validated.payload is None
        assert "Schema validation failed" in validated.validator_notes

    def test_schema_validator_returns_true_accepted(self):
        """Schema validator returning True should keep status accepted."""
        test_payload = {"values": [1, 2, 3]}
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload=test_payload,
            model_used="claude-opus",
            cost_incurred=10.0,
            validator_notes="Initial notes",
        )

        def validator_always_true(payload):
            return True

        validators = {"ObservedValueList": validator_always_true}
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "accepted"
        assert validated.payload == test_payload
        assert validated.model_used == "claude-opus"
        assert validated.cost_incurred == 10.0
        assert validated.validator_notes == "Initial notes"

    def test_rejected_status_skips_schema_validation(self):
        """Rejected results should not trigger schema validation."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="rejected",
            payload=None,
            validator_notes="Subagent error",
            model_used="model",
            cost_incurred=5.0,
        )
        validators = {}  # No validators, would cause error if checked
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "rejected"
        assert validated.payload is None

    def test_escalated_status_skips_schema_validation(self):
        """Escalated results should not trigger schema validation."""
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ObservedValueList",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="escalated",
            payload=None,
            validator_notes="Requires manual decision",
            model_used="model",
            cost_incurred=5.0,
        )
        validators = {}  # No validators, would cause error if checked
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "escalated"
        assert validated.payload is None

    def test_complex_payload_preserved(self):
        """Complex payload structures should be preserved on validation pass."""
        complex_payload = {
            "nested": {
                "data": [
                    {"id": 1, "value": "a"},
                    {"id": 2, "value": "b"},
                ]
            },
            "metrics": {"count": 100, "avg": 42.5},
        }
        envelope = TaskEnvelope(
            capability_required="research",
            cost_ceiling=100.0,
            output_schema_name="ComplexSchema",
            task_id="task-001",
        )
        result = TaskResult(
            task_id="task-001",
            status="accepted",
            payload=complex_payload,
            model_used="model",
            cost_incurred=10.0,
        )

        def complex_validator(payload):
            return (
                isinstance(payload, dict)
                and "nested" in payload
                and "metrics" in payload
            )

        validators = {"ComplexSchema": complex_validator}
        validated = validate_task_result(envelope, result, validators)
        assert validated.status == "accepted"
        assert validated.payload == complex_payload
