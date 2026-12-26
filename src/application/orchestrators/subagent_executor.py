from __future__ import annotations

from typing import Protocol

from src.application.agents.master_agents import AgentOutput
from src.application.workflow.contracts import AgentTaskInput


class RunnableAgent[**P](Protocol):
    def run(self, task: AgentTaskInput, /, *args: P.args, **kwargs: P.kwargs) -> AgentOutput: ...


class SubagentExecutor:
    """Small execution boundary for replaceable specialized subagents.

    The production implementation is intentionally synchronous at this
    boundary because the current agents are local deterministic adapters. A
    remote/model-backed executor can implement the same contract later; the
    orchestrator does not need to know where the subagent runs.
    """

    def execute[**P](
        self, agent: RunnableAgent[P], task: AgentTaskInput, *args: P.args, **kwargs: P.kwargs
    ) -> AgentOutput:
        return agent.run(task, *args, **kwargs)
