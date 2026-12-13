import pytest

from src.application.workflow.simulation import MaxDryRunSimulation


def test_max_dry_run_reaches_review_without_remote_writes():
    bundle = MaxDryRunSimulation(max_workers=5).run(120_000)
    assert bundle.status == "READY_FOR_REVIEW"
    assert bundle.release_id == "simulation-release"
    assert bundle.remote_writes == 0
    assert len(bundle.task_results) == 10
    assert bundle.stages[-1] == "release_audit"


def test_simulation_rejects_invalid_media():
    with pytest.raises(ValueError):
        MaxDryRunSimulation().run(0)
