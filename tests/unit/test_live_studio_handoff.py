"""Live Studio handoff local real session/CLI tests, no remote auth or writes."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.application.services.daily_session_store import (
    DailySessionError,
    DailySessionStore,
    write_json,
)
from src.application.services.daily_workflow import DailyWorkflow
from src.application.services.live_studio_handoff import build_live_studio_handoff
from src.interfaces.cli.daily_commands import daily

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
SESSION = "studio-test"
LIVE = "v_geZuVYDic"


def _setup(root: Path, *, stage: str = "LIVE_ACTIVE") -> DailySessionStore:
    store = DailySessionStore(root / "live_sessions", CHANNEL)
    directory = store.directory(SESSION)
    directory.mkdir(parents=True)
    package = directory / "packages" / "live-test.json"
    package.parent.mkdir()
    write_json(
        package,
        {
            "session_id": SESSION,
            "channel_id": CHANNEL,
            "metadata": {"title": "test"},
            "thumbnail_policy": "keep_current",
        },
    )
    state = {
        "session_id": SESSION,
        "channel_id": CHANNEL,
        "phase": stage,
        "status": stage,
        "date": "2026-12-25",
        "created_at": "2026-12-25T12:00:00+00:00",
        "context": {"game": "Arma Reforger"},
        "sources": [],
        "candidates": {},
        "formats": {},
        "live_package": str(package),
    }
    if stage == "LIVE_ACTIVE":
        state.update(
            live_id=LIVE,
            live_result={
                "status": "VERIFIED",
                "video_id": LIVE,
                "metadata_readback_matches": True,
                "binding_persisted_before_write": True,
                "thumbnail_readback_matches": None,
            },
            live_api_package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
        )
    store.save(state)
    return store


def _ops(handoff):
    return {row["operation"]: row for row in handoff["operations"]}


def _receipt(store, op, value):
    state = store.load(SESSION)
    handoff = build_live_studio_handoff(state)
    directory = store.directory(SESSION)
    evidence = directory / "studio-evidence" / f"{op}.txt"
    evidence.parent.mkdir(exist_ok=True)
    evidence.write_text("synthetic local readback fixture", encoding="utf-8")
    return {
        "target": handoff["target"],
        "stage": handoff["stage"],
        "package_sha256": handoff["package_sha256"],
        "processing_evidence_sha256": handoff["processing_evidence_sha256"],
        "operation": op,
        "outcome": "READBACK_MATCHED",
        "observed_at": datetime.now(UTC).isoformat(),
        "evidence_file": str(evidence.relative_to(directory)),
        "evidence_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        "before": value,
        "expected": value,
        "after": value,
        "reopened": value,
    }


def test_prepare_local_never_claims_studio_ready(tmp_path):
    store = _setup(tmp_path, stage="PREPARED")
    handoff = build_live_studio_handoff(store.load(SESSION))
    assert handoff["stage"] == "PREPARATION"
    assert handoff["status"] == "STUDIO_ASSISTED_PENDING"
    assert not handoff["ready_for_full_application"]
    assert handoff["target"]["video_id"] is None


def test_active_rerun_api_verified_still_studio_pending(tmp_path):
    store = _setup(tmp_path)
    workflow = DailyWorkflow(store, None, lambda _: None)
    for _ in range(2):
        result = workflow.activate(SESSION, publication=None, wait_seconds=0)
        assert result["status"] == "STUDIO_ASSISTED_PENDING"
        assert result["api_status"] == "VERIFIED"
        ops = _ops(result["studio_handoff"])
        assert ops["metadata"]["status"] == "API_READBACK_VERIFIED"
        assert ops["thumbnail"]["status"] == "PENDING_REVIEW"
        assert ops["card"]["status"] == "DEFERRED_LIVE_ACTIVE"
        assert ops["end_screen"]["status"] == "DEFERRED_LIVE_ACTIVE"
    assert store.load(SESSION)["live_result"]["status"] == "VERIFIED"


def test_finish_then_processing_readback_releases_navigation_review(tmp_path):
    store = _setup(tmp_path)
    workflow = DailyWorkflow(store, None, lambda _: None)
    result = workflow.finish(SESSION, sources=(), live_id=LIVE)
    assert result["status"] == "LIVE_ENCERRADA"
    assert _ops(result["studio_handoff"])["card"]["status"] == "AWAITING_PROCESSING_EVIDENCE"
    receipt = _receipt(
        store,
        "replay_processing",
        {"processing_status": "succeeded", "duration_seconds": 120, "made_for_kids": False},
    )
    handoff = workflow.live_studio_status(SESSION, receipt=receipt)
    assert _ops(handoff)["card"]["status"] == "PENDING_REVIEW"
    assert _ops(handoff)["end_screen"]["status"] == "PENDING_REVIEW"
    assert not handoff["ready_for_full_application"]


def test_real_cli_receipt_and_rerun_recheck(tmp_path):
    store = _setup(tmp_path)
    receipt = _receipt(store, "game", "Arma Reforger")
    path = tmp_path / "receipt.json"
    write_json(path, receipt)
    runner = CliRunner()
    args = ["status da live", "--session-id", SESSION]
    env = {"STORAGE_PATH": str(tmp_path), "YOUTUBE_EXPECTED_CHANNEL_ID": CHANNEL}
    result = runner.invoke(daily, [*args, "--studio-receipt", str(path)], env=env)
    assert result.exit_code == 0, result.output
    assert (
        _ops(json.loads(result.output)["studio_handoff"])["game"]["status"]
        == "ASSISTED_READBACK_RECORDED"
    )
    rerun = runner.invoke(daily, args, env=env)
    assert rerun.exit_code == 0, rerun.output
    assert (
        _ops(json.loads(rerun.output)["studio_handoff"])["game"]["status"]
        == "ASSISTED_READBACK_RECORDED"
    )
    (store.directory(SESSION) / receipt["evidence_file"]).write_text("changed", encoding="utf-8")
    rerun = runner.invoke(daily, args, env=env)
    assert _ops(json.loads(rerun.output)["studio_handoff"])["game"]["status"] == "PENDING_REVIEW"


@pytest.mark.parametrize(
    "change",
    [
        {"target": {"session_id": SESSION, "channel_id": CHANNEL, "video_id": "7LexwyMFI2c"}},
        {"package_sha256": "wrong"},
        {"reopened": True},
        {"before": "wrong"},  # missing exact approval
        {"evidence_sha256": "wrong"},
    ],
)
def test_receipt_mismatch_not_recorded(tmp_path, change):
    store = _setup(tmp_path)
    receipt = dict(_receipt(store, "game", "Arma Reforger"), **change)
    with pytest.raises(DailySessionError):
        DailyWorkflow(store, None, lambda _: None).live_studio_status(SESSION, receipt=receipt)
    assert not store.load(SESSION).get("live_studio_receipts")


def test_active_deferred_card_receipt_refused(tmp_path):
    store = _setup(tmp_path)
    receipt = _receipt(store, "card", {"elements": [{"type": "video", "time_seconds": 20}]})
    with pytest.raises(DailySessionError, match="não elegível"):
        DailyWorkflow(store, None, lambda _: None).live_studio_status(SESSION, receipt=receipt)


def _processing(store, status="succeeded", made_for_kids=False):
    workflow = DailyWorkflow(store, None, lambda _: None)
    if not store.load(SESSION).get("ended_at"):
        workflow.finish(SESSION, sources=(), live_id=LIVE)
    receipt = _receipt(
        store,
        "replay_processing",
        {"processing_status": status, "duration_seconds": 120, "made_for_kids": made_for_kids},
    )
    return workflow.live_studio_status(SESSION, receipt=receipt)


def test_arbitrary_finish_id_requires_exact_target_readback(tmp_path):
    store = _setup(tmp_path, stage="PREPARED")
    workflow = DailyWorkflow(store, None, lambda _: None)
    result = workflow.finish(SESSION, sources=(), live_id=LIVE)
    assert result["studio_handoff"]["target_proof"] is None
    assert _ops(result["studio_handoff"])["card"]["status"] == "WAITING_TARGET_VERIFICATION"
    with pytest.raises(DailySessionError):
        workflow.live_studio_status(SESSION, receipt=_receipt(store, "game", "Arma Reforger"))
    value = {
        "channel_id": CHANNEL,
        "video_id": LIVE,
        "session_date": "2026-12-25",
        "actual_start": "2026-12-25T13:00:00+00:00",
    }
    handoff = workflow.live_studio_status(
        SESSION, receipt=_receipt(store, "target_verification", value)
    )
    assert handoff["target_proof"] == "MANUAL_READBACK_RECORDED_NOT_AUTHENTICATED"
    assert handoff["remote_studio_verified"] is False
    assert _ops(handoff)["card"]["status"] == "AWAITING_PROCESSING_EVIDENCE"


def test_zero_cards_reason_and_processing_revision(tmp_path):
    store = _setup(tmp_path)
    workflow = DailyWorkflow(store, None, lambda _: None)
    _processing(store)
    with pytest.raises(DailySessionError):
        workflow.live_studio_status(SESSION, receipt=_receipt(store, "card", {"elements": []}))
    valid = _receipt(
        store,
        "card",
        {"elements": [], "zero_cards_reason": "Nenhuma transição pertinente observada."},
    )
    handoff = workflow.live_studio_status(SESSION, receipt=valid)
    assert _ops(handoff)["card"]["status"] == "ASSISTED_READBACK_RECORDED"
    handoff = _processing(store, "processing")
    assert _ops(handoff)["card"]["status"] == "AWAITING_PROCESSING_EVIDENCE"
    assert _ops(handoff)["replay_processing"]["status"] == "PROCESSING_PENDING"
    handoff = _processing(store)
    assert _ops(handoff)["card"]["status"] == "PENDING_REVIEW"


@pytest.mark.parametrize(
    "element",
    [
        {"type": "bogus", "time_seconds": 20},
        {"type": "video", "time_seconds": "20"},
        {"type": "video", "time_seconds": 121},
        {
            "type": "video",
            "time_seconds": 20,
            "destination_id": "7LexwyMFI2c",
            "destination_readback": {"id": "7LexwyMFI2c", "channel_id": "wrong"},
        },
    ],
)
def test_navigation_rejects_invalid_element(tmp_path, element):
    store = _setup(tmp_path)
    _processing(store)
    with pytest.raises(DailySessionError):
        DailyWorkflow(store, None, lambda _: None).live_studio_status(
            SESSION, receipt=_receipt(store, "card", {"elements": [element]})
        )


def test_end_screen_subscription_and_target(tmp_path):
    store = _setup(tmp_path)
    _processing(store)
    elements = [
        {
            "type": "subscribe",
            "time_seconds": 100,
            "end_seconds": 120,
            "destination_id": CHANNEL,
            "destination_readback": {"id": CHANNEL, "channel_id": CHANNEL},
        },
        {
            "type": "video",
            "time_seconds": 105,
            "end_seconds": 120,
            "destination_id": "7LexwyMFI2c",
            "destination_readback": {"id": "7LexwyMFI2c", "channel_id": CHANNEL},
        },
    ]
    workflow = DailyWorkflow(store, None, lambda _: None)
    handoff = workflow.live_studio_status(
        SESSION, receipt=_receipt(store, "end_screen", {"elements": elements})
    )
    assert _ops(handoff)["end_screen"]["status"] == "ASSISTED_READBACK_RECORDED"
    handoff = _processing(store, made_for_kids=True)
    assert _ops(handoff)["end_screen"]["status"] == "NOT_APPLICABLE_VERIFIED"


def test_changed_package_cannot_claim_prior_api_result(tmp_path):
    store = _setup(tmp_path)
    state = store.load(SESSION)
    write_json(
        Path(state["live_package"]),
        {
            "channel_id": CHANNEL,
            "session_id": SESSION,
            "metadata": {"title": "changed", "title_gate": "internal"},
            "thumbnail_policy": "keep_current",
        },
    )
    result = DailyWorkflow(store, None, lambda _: None).activate(
        SESSION, publication=None, wait_seconds=0
    )
    assert result["api_status"] == "HISTORICAL_VERIFIED"
    assert _ops(result["studio_handoff"])["metadata"]["expected"] == {"title": "changed"}
