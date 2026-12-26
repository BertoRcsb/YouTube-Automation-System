import time

import pytest

from src.application.workflow.parallel_agents import AgentTask, ParallelSubagentRunner


def test_independent_agents_run_and_dependents_wait():
    events = []

    def producer(value):
        events.append(value)
        time.sleep(0.01)
        return value

    runner = ParallelSubagentRunner({"probe": producer, "analysis": producer}, max_workers=2)
    results = runner.run(
        [
            AgentTask("a", "probe", payload="a"),
            AgentTask("b", "probe", payload="b"),
            AgentTask("c", "analysis", dependencies=("a", "b"), payload="c"),
        ]
    )
    assert [result.status for result in results] == ["PASSED", "PASSED", "PASSED"]
    assert events[-1] == "c"


def test_failed_dependency_blocks_downstream_agent():
    def fail(_):
        raise RuntimeError("boom")

    runner = ParallelSubagentRunner({"fail": fail, "next": lambda _: "unused"})
    results = runner.run([AgentTask("a", "fail"), AgentTask("b", "next", dependencies=("a",))])
    assert results[0].status == "FAILED"
    assert results[1].status == "BLOCKED"


def test_missing_dependency_is_rejected():
    with pytest.raises(ValueError):
        ParallelSubagentRunner({}).run([AgentTask("a", "missing", dependencies=("x",))])


def test_validator_retries_three_revisions_and_two_alternatives():
    attempts = []

    def producer(payload):
        attempts.append(payload)
        return {"ok": False}

    runner = ParallelSubagentRunner(
        {"producer": producer},
        max_attempts=5,
        validators={"producer": lambda output, payload: (output["ok"], "QUALITY_GATE")},
    )
    result = runner.run([AgentTask("a", "producer")])[0]
    assert result.status == "BLOCKED"
    assert len(attempts) == 5
    assert attempts[-1]["attempt"] == 5
    assert attempts[-1]["revision_feedback"] == ["QUALITY_GATE"] * 5
