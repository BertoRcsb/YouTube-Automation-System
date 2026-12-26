from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .parallel_agents import AgentTask, ParallelSubagentRunner
from .release import ReleaseBuilder


@dataclass(frozen=True)
class SimulationBundle:
    status: str
    stages: tuple[str, ...]
    task_results: tuple[dict[str, Any], ...]
    release_id: str | None
    remote_writes: int


class MaxDryRunSimulation:
    """Runs the orchestration contract locally without YouTube side effects."""

    def __init__(self, max_workers: int = 4) -> None:
        self.runner = ParallelSubagentRunner(
            {
                "probe": lambda payload: {"duration_ms": payload["duration_ms"]},
                "profile": lambda payload: {"profile": "GENERAL", "confidence": 0.0},
                "capability": lambda payload: {"required": ["visual_analysis"]},
                "segment": lambda payload: {"segments": 1},
                "evidence": lambda payload: {"evidence": True},
                "edit": lambda payload: {"objective": "PRESERVE"},
                "render_qa": lambda payload: {"passed": True},
                "seo": lambda payload: {"titles": ["Evidence-based title"]},
                "thumbnail": lambda payload: {"concepts": 3},
                "release_audit": lambda payload: {"passed": True},
            },
            max_workers=max_workers,
        )

    def run(self, duration_ms: int, spec_hash: str = "simulation-spec") -> SimulationBundle:
        if duration_ms <= 0:
            raise ValueError("duration_ms must be positive")
        tasks = [
            AgentTask("probe", "probe", payload={"duration_ms": duration_ms}),
            AgentTask("profile", "profile", dependencies=("probe",), payload={}),
            AgentTask("capability", "capability", dependencies=("profile",), payload={}),
            AgentTask("segment", "segment", dependencies=("capability",), payload={}),
            AgentTask("evidence", "evidence", dependencies=("segment",), payload={}),
            AgentTask("edit", "edit", dependencies=("evidence",), payload={}),
            AgentTask("render_qa", "render_qa", dependencies=("edit",), payload={}),
            AgentTask("seo", "seo", dependencies=("render_qa",), payload={}),
            AgentTask("thumbnail", "thumbnail", dependencies=("render_qa",), payload={}),
            AgentTask(
                "release_audit", "release_audit", dependencies=("seo", "thumbnail"), payload={}
            ),
        ]
        results = self.runner.run(tasks)
        result_payloads = tuple(
            {
                "task_id": result.task_id,
                "agent_name": result.agent_name,
                "status": result.status,
                "output": result.output,
                "error": result.error,
            }
            for result in results
        )
        if any(result.status != "PASSED" for result in results):
            return SimulationBundle(
                status="BLOCKED",
                stages=tuple(task.task_id for task in tasks),
                task_results=result_payloads,
                release_id=None,
                remote_writes=0,
            )
        artifacts = {
            "video": {"duration_ms": duration_ms},
            "metadata": results[7].output,
            "thumbnail": results[8].output,
            "timeline": {"duration_ms": duration_ms},
            "evidence": results[4].output,
        }
        release = ReleaseBuilder(spec_hash).build("simulation-release", artifacts)
        return SimulationBundle(
            status="READY_FOR_REVIEW",
            stages=tuple(task.task_id for task in tasks),
            task_results=result_payloads,
            release_id=release.release_id,
            remote_writes=0,
        )
