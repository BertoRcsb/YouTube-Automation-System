from pathlib import Path

from src.application.workflow.local_store import LocalRunStore


def test_local_store_round_trip(tmp_path: Path):
    store = LocalRunStore(tmp_path)
    path = store.save("run-1", {"status": "READY_FOR_REVIEW"})
    assert path.exists()
    assert store.load("run-1")["status"] == "READY_FOR_REVIEW"
