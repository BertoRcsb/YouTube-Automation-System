import pytest

from src.application.workflow.review_protocol import DeterministicReviewer, RetryPlan, build_attempt


def test_retry_policy_has_three_revisions_and_two_alternatives():
    plan = RetryPlan()
    assert plan.max_attempts == 5
    assert [plan.kind_for(i) for i in range(1, 6)] == ["REVISION"] * 3 + [
        "INDEPENDENT_ALTERNATIVE"
    ] * 2
    with pytest.raises(ValueError):
        plan.kind_for(6)


def test_reviewer_is_independent_and_requires_evidence():
    reviewer = DeterministicReviewer()
    result = reviewer.review("task", {"title": "x"}, None)
    assert result.decision == "REVISE"
    assert "EVIDENCE_MISSING" in result.reasons


def test_attempt_is_hashable_and_typed():
    result = DeterministicReviewer().review("task", {"x": 1}, {"timestamp": 1})
    attempt = build_attempt("task", 1, {"x": 1}, result)
    assert len(attempt.output_hash) == 64
    assert attempt.kind == "REVISION"
