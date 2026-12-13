"""Guardian test: ensure _next_state stays in sync with TASK_REGISTRY.

This test prevents drift between the hardcoded transition table in
master_orchestrator._next_state and the next_state field in TASK_REGISTRY.
"""

from __future__ import annotations

import pytest

from src.application.orchestrators.master_orchestrator import YouTubeMasterOrchestrator
from src.application.workflow.task_registry import TASK_REGISTRY, task_spec_for
from src.domain.enums.workflow_state import WorkflowState


class TestNextStateMatchesRegistry:
    """All states in TASK_REGISTRY must have matching _next_state transitions."""

    def test_all_registry_states_match_next_state(self):
        """For every state in TASK_REGISTRY, _next_state must return the same transition."""
        for state, spec in TASK_REGISTRY.items():
            actual = YouTubeMasterOrchestrator._next_state(state)
            expected = spec.next_state
            assert actual == expected, (
                f"State {state.value}: _next_state returned {actual.value} "
                f"but TASK_REGISTRY has {expected.value}"
            )

    def test_fallback_ingested_to_media_validated(self):
        """INGESTED is not in TASK_REGISTRY; verify explicit fallback value."""
        actual = YouTubeMasterOrchestrator._next_state(WorkflowState.INGESTED)
        expected = WorkflowState.MEDIA_VALIDATED
        assert actual == expected, (
            f"INGESTED fallback: expected {expected.value}, got {actual.value}"
        )

    def test_fallback_video_analyzed_to_research_complete(self):
        """VIDEO_ANALYZED is not in TASK_REGISTRY; verify explicit fallback value."""
        actual = YouTubeMasterOrchestrator._next_state(WorkflowState.VIDEO_ANALYZED)
        expected = WorkflowState.RESEARCH_COMPLETE
        assert actual == expected, (
            f"VIDEO_ANALYZED fallback: expected {expected.value}, got {actual.value}"
        )

    def test_unknown_terminal_states_return_self(self):
        """Terminal/unknown states should return themselves (idempotent)."""
        terminal_states = [
            WorkflowState.BLOCKED,
            WorkflowState.FAILED,
            WorkflowState.LEARNED,
            WorkflowState.PUBLISHED,
            WorkflowState.CANCELLED,
        ]
        for state in terminal_states:
            actual = YouTubeMasterOrchestrator._next_state(state)
            assert actual == state, (
                f"Terminal state {state.value} should return itself, got {actual.value}"
            )
