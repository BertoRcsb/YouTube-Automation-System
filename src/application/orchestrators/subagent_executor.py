from __future__ import annotations

from typing import Any, Protocol

from src.application.agents.master_agents import AgentOutput
from src.application.workflow.contracts import AgentTaskInput


class RunnableAgent(Protocol):
    def run(self, task: AgentTaskInput, **kwargs: Any) -> AgentOutput: ...


class SubagentExecutor:
    """Small execution boundary for replaceable specialized subagents.

    The production implementation is intentionally synchronous at this
    boundary because the current agents are local deterministic adapters. A
    remote/model-backed executor can implement the same contract later; the
    orchestrator does not need to know where the subagent runs.
    """

    def execute(self, agent: RunnableAgent, task: AgentTaskInput, **kwargs: Any) -> AgentOutput:
        return agent.run(task, **kwargs)
