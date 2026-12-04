from __future__ import annotations

import pytest

from src.application.services.idempotency import build_idempotency_key
from src.application.services.thumbnail_pipeline import ThumbnailTitlePairService
from src.application.services.workflow_state_machine import (
    InvalidStateTransition,
    validate_transition,
)
from src.application.workflow.contracts import WorkflowState
from src.interfaces.cli.main import _upload_video


@pytest.mark.unit
def test_workflow_transition_allows_expected_step():
    validate_transition(WorkflowState.INGESTED, WorkflowState.MEDIA_VALIDATED)


@pytest.mark.unit
def test_workflow_transition_rejects_skip_ahead():
    with pytest.raises(InvalidStateTransition):
        validate_transition(WorkflowState.INGESTED, WorkflowState.PUBLISHED)


@pytest.mark.unit
def test_idempotency_key_is_stable():
    first = build_idempotency_key("run-1", "publish", "youtube", {"a": 1})
    second = build_idempotency_key("run-1", "publish", "youtube", {"a": 1})
    third = build_idempotency_key("run-1", "publish", "youtube", {"a": 2})

    assert first == second
    assert first != third


@pytest.mark.unit
def test_thumbnail_pair_scores_redundant_text_lower():
    service = ThumbnailTitlePairService()
    redundant = service.score(title="Arma Reforger PS5", thumbnail_text="Arma Reforger PS5")
    curious = service.score(title="Arma Reforger PS5", thumbnail_text="ISSO É PS5?")

    assert curious["non_redundancy"] > redundant["non_redundancy"]
    assert curious["curiosity"] >= redundant["curiosity"]


@pytest.mark.asyncio
async def test_upload_video_requires_approved_workflow_run():
    # The legacy upload path is blocked before any workflow lookup: it has no
    # OrderLedger authorization/readback, so it must refuse with RuntimeError.
    with pytest.raises(RuntimeError, match=r"Legacy remote upload/metadata/thumbnail is blocked"):
        await _upload_video(
            file_path="/tmp/nonexistent.mp4",
            game="Arma Reforger",
            title=None,
            description=None,
            tags=None,
            thumbnail=None,
            privacy="private",
            category_id="20",
            workflow_run_id=None,
        )

