from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class AgentTask:
    task_id: str
    agent_name: str
    dependencies: tuple[str, ...] = ()
    payload: Any = None


@dataclass(frozen=True, slots=True)
class AgentTaskResult:
    task_id: str
    agent_name: str
    status: str
    output: Any = None
    error: str | None = None


class ParallelSubagentRunner:
    """Executes ready subagents concurrently without allowing them to mutate workflow state."""

    def __init__(
        self,
        agents: dict[str, Callable[[Any], Any]],
        max_workers: int = 4,
        validators: dict[str, Callable[[Any, Any], tuple[bool, str]]] | None = None,
        max_attempts: int = 5,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be positive")
        self._agents = agents
        self._max_workers = max_workers
        self._validators = validators or {}
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        self._max_attempts = max_attempts

    def run(self, tasks: list[AgentTask]) -> list[AgentTaskResult]:
        task_map = {task.task_id: task for task in tasks}
        if len(task_map) != len(tasks):
            raise ValueError("task IDs must be unique")
        self._validate_dependencies(task_map)
        completed: dict[str, AgentTaskResult] = {}
        pending = set(task_map)
        with ThreadPoolExecutor(max_workers=self._max_workers) as pool:
            while pending:
                ready = [
                    task_map[task_id]
                    for task_id in sorted(pending)
                    if all(
                        dep in completed and completed[dep].status == "PASSED"
                        for dep in task_map[task_id].dependencies
                    )
                ]
                blocked = [
                    task_map[task_id]
                    for task_id in sorted(pending)
                    if all(dep in completed for dep in task_map[task_id].dependencies)
                    and any(
                        completed[dep].status != "PASSED" for dep in task_map[task_id].dependencies
                    )
                ]
                for task in blocked:
                    completed[task.task_id] = AgentTaskResult(
                        task.task_id, task.agent_name, "BLOCKED", error="dependency failed"
                    )
                    pending.remove(task.task_id)
                if not ready:
                    if pending:
                        raise RuntimeError(
                            "scheduler made no progress; dependency cycle or invalid state"
                        )
                    break
                futures: dict[Future[Any], AgentTask] = {}
                for task in ready:
                    pending.remove(task.task_id)
                    futures[pool.submit(self._execute, task)] = task
                for future in as_completed(futures):
                    task = futures[future]
                    try:
                        completed[task.task_id] = future.result()
                    except Exception as exc:  # noqa: BLE001 - converted to auditable task result
                        completed[task.task_id] = AgentTaskResult(
                            task.task_id, task.agent_name, "FAILED", error=str(exc)
                        )
        return [completed[task.task_id] for task in tasks]

    def _execute(self, task: AgentTask) -> AgentTaskResult:
        agent = self._agents.get(task.agent_name)
        if agent is None:
            return AgentTaskResult(
                task.task_id, task.agent_name, "FAILED", error="agent not registered"
            )
        validator = self._validators.get(task.agent_name)
        revision_feedback: list[str] = []
        for attempt in range(1, self._max_attempts + 1):
            payload = task.payload
            if revision_feedback:
                payload = {
                    "input": task.payload,
                    "attempt": attempt,
                    "revision_feedback": revision_feedback,
                }
            try:
                output = agent(payload)
            except Exception as exc:  # noqa: BLE001
                return AgentTaskResult(task.task_id, task.agent_name, "FAILED", error=str(exc))
            if validator is None:
                return AgentTaskResult(task.task_id, task.agent_name, "PASSED", output=output)
            passed, reason = validator(output, payload)
            if passed:
                return AgentTaskResult(task.task_id, task.agent_name, "PASSED", output=output)
            revision_feedback.append(reason or "validator rejected output")
        return AgentTaskResult(
            task.task_id,
            task.agent_name,
            "BLOCKED",
            error=f"validation failed after {self._max_attempts} attempts: {'; '.join(revision_feedback)}",
        )

    @staticmethod
    def _validate_dependencies(tasks: dict[str, AgentTask]) -> None:
        for task in tasks.values():
            missing = set(task.dependencies) - tasks.keys()
            if missing:
                raise ValueError(f"task {task.task_id} has missing dependencies: {sorted(missing)}")
