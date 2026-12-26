from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .universal_contracts import TaskAttempt, ValidationResult


class IndependentReviewer(Protocol):
    def review(self, task_id: str, artifact: Any, evidence: Any) -> ValidationResult: ...


@dataclass(frozen=True)
class RetryPlan:
    semantic_revisions: int = 3
    independent_alternatives: int = 2

    @property
    def max_attempts(self) -> int:
        return self.semantic_revisions + self.independent_alternatives

    def kind_for(self, attempt: int) -> str:
        if attempt < 1 or attempt > self.max_attempts:
            raise ValueError(f"attempt must be between 1 and {self.max_attempts}")
        return "REVISION" if attempt <= self.semantic_revisions else "INDEPENDENT_ALTERNATIVE"


@dataclass(frozen=True)
class DeterministicReviewer:
    """Independent review boundary; it never changes workflow state."""

    validator_name: str = "independent_reviewer"

    def review(self, task_id: str, artifact: Any, evidence: Any) -> ValidationResult:
        if artifact is None:
            return ValidationResult(
                decision="REJECT",
                reasons=("ARTIFACT_MISSING",),
                revision_instructions=("produce a valid artifact",),
                validator=self.validator_name,
            )
        if evidence is None:
            return ValidationResult(
                decision="REVISE",
                reasons=("EVIDENCE_MISSING",),
                revision_instructions=("attach traceable evidence",),
                validator=self.validator_name,
            )
        return ValidationResult(decision="PASS", validator=self.validator_name)


def build_attempt(
    task_id: str,
    attempt: int,
    artifact: Any,
    result: ValidationResult,
    retry_plan: RetryPlan | None = None,
) -> TaskAttempt:
    import hashlib
    import json

    encoded = json.dumps(artifact, default=str, sort_keys=True, separators=(",", ":")).encode()
    plan = retry_plan or RetryPlan()
    return TaskAttempt(
        task_id=task_id,
        attempt=attempt,
        kind=plan.kind_for(attempt),
        output_hash=hashlib.sha256(encoded).hexdigest(),
        validation=result,
    )
