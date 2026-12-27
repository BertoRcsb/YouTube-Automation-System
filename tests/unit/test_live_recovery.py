"""Offline recovery fixtures: local provenance/CLI/ledger only, no API acceptance claim."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner
from PIL import Image

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_session_store import SAO_PAULO, DailySessionStore, write_json
from src.application.services.daily_workflow import DailyWorkflow
from src.application.services.live_recovery import (
    RecoveryPendingError,
    _package_name,
    child_id,
    create_recovery_child,
    load_recovery_child,
    validate_broadcast_evidence,
    verified_source,
)
from src.domain.value_objects.owner_order import OwnerOrder
from src.interfaces.cli.main import cli

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
SOURCE = "v_geZuVYDic"
TARGET = "7LexwyMFI2c"
SESSION = "source-test"


def _source(tmp_path: Path):
    """Real local store, order and package; synthetic historic receipt fixture."""
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    ledger = OrderLedger(tmp_path / "authority" / "orders")
    directory = store.directory(SESSION)
    directory.mkdir(parents=True)
    art = directory / "approved.jpg"
    Image.new("RGB", (128, 72), (20, 100, 120)).save(art)
    thumb_hash = hashlib.sha256(art.read_bytes()).hexdigest()
    now = datetime.now(UTC)
    created = (now - timedelta(hours=2)).isoformat()
    date = (now - timedelta(hours=2)).astimezone(SAO_PAULO).date().isoformat()
    metadata = {
        "title": "Sessão de teste",
        "description": "Descrição aprovada",
        "tags": ["arma reforger", "ps5"],
        "category_id": "20",
        "default_language": None,
        "default_audio_language": None,
    }
    package = {
        "session_id": SESSION,
        "run_id": SESSION,
        "channel_id": CHANNEL,
        "kind": "live",
        "created_at": created,
        "local_date": date,
        "context": {"game": "Arma Reforger", "platform": "PS5"},
        "metadata": metadata,
        "thumbnail_policy": "custom",
        "thumbnail_path": str(art),
        "thumbnail_sha256": thumb_hash,
        "report": {"status": "READY_FOR_REVIEW"},
    }
    path = directory / "packages" / _package_name(package)
    write_json(path, package)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    order_id = "original-test"
    ledger.register(
        order_id,
        OwnerOrder(
            channel_id=CHANNEL,
            target="next_live_once",
            operations=frozenset({"metadata", "thumbnail"}),
            selection_policy="all_strong",
            schedule_slots=(),
            cost_policy="standard",
            algorithm_versions={"daily_publication": "1"},
            issued_at=now - timedelta(hours=1),
        ),
        package_path=str(path),
        payload_sha256=digest,
    )
    ledger.finalize(order_id)
    write_json(
        directory / "snapshots" / f"{order_id}-{SOURCE}.json",
        {"channel_id": CHANNEL, "metadata": {"title": "before"}},
    )
    store.save(
        {
            "session_id": SESSION,
            "channel_id": CHANNEL,
            "phase": "LIVE_FINISHED",
            "status": "LIVE_FINISHED",
            "date": date,
            "created_at": created,
            "ended_at": now.isoformat(),
            "context": package["context"],
            "candidates": {},
            "formats": {},
            "sources": [],
            "references": [],
            "live_id": SOURCE,
            "live_order": order_id,
            "live_package": str(path),
            "live_api_package_sha256": digest,
            "live_result": {
                "status": "VERIFIED",
                "video_id": SOURCE,
                "live_id": SOURCE,
                "binding_persisted_before_write": True,
                "metadata_readback_matches": True,
                "thumbnail_readback_matches": True,
            },
            "live_studio_receipts": {"old": "must not copy"},
            "owner_short_segments": [{"start_s": 0, "end_s": 3}],
        }
    )
    return store, ledger


def _env(tmp_path):
    return {"STORAGE_PATH": str(tmp_path), "YOUTUBE_EXPECTED_CHANNEL_ID": CHANNEL}


def _local_preflight(store, ledger):
    # Synthetic input to local clone validation only. Does not prove Meta/YouTube
    # authorization or a real completed/active live (remote gate NOT_RUN).
    _, _, p = verified_source(store, ledger, SESSION, TARGET)
    return {
        **p,
        "channel_id": CHANNEL,
        "observed_at": datetime.now(UTC).isoformat(),
        "source_metadata_verified": True,
        "source_thumbnail_visual_verified": True,
    }


def test_real_cli_local_only_preview_preserves_source(tmp_path):
    store, _ = _source(tmp_path)
    before = (store.directory(SESSION) / "daily.json").read_bytes()
    result = CliRunner().invoke(
        cli,
        [
            "recover-live",
            "prepare",
            "--source-session",
            SESSION,
            "--target-live",
            TARGET,
            "--finalizando",
            "--local-only",
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["status"] == "PENDING_REMOTE_PREFLIGHT"
    assert report["preview"]["title"].endswith(" | FINALIZANDO")
    assert not store.directory(child_id(CHANNEL, SESSION, TARGET)).exists()
    assert (store.directory(SESSION) / "daily.json").read_bytes() == before


@pytest.mark.parametrize(
    "change",
    [
        {"ended_at": None},
        {"live_api_package_sha256": "wrong"},
        {"live_result": {"status": "VERIFIED", "video_id": SOURCE}},
    ],
)
def test_real_cli_missing_proof_blocks_before_client(tmp_path, change):
    store, _ = _source(tmp_path)
    state = store.load(SESSION)
    state.update(change)
    store.save(state)
    result = CliRunner().invoke(
        cli,
        ["recover-live", "prepare", "--source-session", SESSION, "--target-live", TARGET],
        env=_env(tmp_path),
    )
    assert result.exit_code == 2
    assert json.loads(result.output)["status"] == "PENDING"
    assert not store.directory(child_id(CHANNEL, SESSION, TARGET)).exists()


def test_child_clone_idempotent_no_old_clock_or_receipts(tmp_path):
    store, ledger = _source(tmp_path)
    before = (store.directory(SESSION) / "daily.json").read_bytes()
    evidence = _local_preflight(store, ledger)
    child = create_recovery_child(
        store, ledger, SESSION, TARGET, finalizando=True, preflight=evidence
    )
    again = create_recovery_child(
        store, ledger, SESSION, TARGET, finalizando=True, preflight=_local_preflight(store, ledger)
    )
    assert child == again
    assert child["session_id"] != SESSION and not child.get("live_id")
    assert not child.get("live_order") and not child.get("live_studio_receipts")
    assert not child.get("owner_short_segments") and child["candidates"] == {}
    assert (store.directory(SESSION) / "daily.json").read_bytes() == before
    package = json.loads(Path(child["live_package"]).read_text())
    assert package["metadata"]["title"].endswith(" | FINALIZANDO")
    assert (
        hashlib.sha256(Path(child["recovery_art_path"]).read_bytes()).hexdigest()
        == package["thumbnail_sha256"]
    )
    assert (
        package["recovery"]["source_video_id"] == SOURCE
        and package["recovery"]["target_video_id"] == TARGET
    )
    with pytest.raises(RecoveryPendingError):
        create_recovery_child(store, ledger, SESSION, TARGET, finalizando=False, preflight=evidence)


def test_exact_order_and_hash_no_implicit_activation(tmp_path):
    store, ledger = _source(tmp_path)
    child = create_recovery_child(
        store, ledger, SESSION, TARGET, finalizando=False, preflight=_local_preflight(store, ledger)
    )
    path = Path(child["live_package"])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    publication = DailyPublication(store=store, ledger=ledger)
    with pytest.raises(ValueError):
        publication.register_live(
            channel_id=CHANNEL, session_id=child["session_id"], package_path=str(path)
        )
    with pytest.raises(ValueError):
        DailyWorkflow(store, None, lambda _: None).activate(
            child["session_id"], publication=None, wait_seconds=0
        )
    order = publication.register_live(
        channel_id=CHANNEL,
        session_id=child["session_id"],
        package_path=str(path),
        recovery_approval_sha256=digest,
    )
    record, _ = ledger.load_package(order)
    assert record["target"] == TARGET
    state = store.load(child["session_id"])
    state["live_order"] = order
    store.save(state)
    assert (
        publication.register_live(
            channel_id=CHANNEL,
            session_id=child["session_id"],
            package_path=str(path),
            recovery_approval_sha256=digest,
        )
        == order
    )
    result = CliRunner().invoke(
        cli,
        [
            "recover-live",
            "apply",
            "--source-session",
            SESSION,
            "--target-live",
            TARGET,
            "--package-sha256",
            "0" * 64,
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 2 and json.loads(result.output)["remote_write_performed"] is False


def test_art_or_package_change_blocks_child(tmp_path):
    store, ledger = _source(tmp_path)
    child = create_recovery_child(
        store, ledger, SESSION, TARGET, finalizando=False, preflight=_local_preflight(store, ledger)
    )
    Path(child["recovery_art_path"]).write_bytes(b"altered")
    with pytest.raises(RecoveryPendingError):
        load_recovery_child(store, ledger, SESSION, TARGET)


def test_stale_preflight_refuses_clone(tmp_path):
    store, ledger = _source(tmp_path)
    proof = _local_preflight(store, ledger)
    proof["observed_at"] = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    with pytest.raises(RecoveryPendingError, match="expirado"):
        create_recovery_child(store, ledger, SESSION, TARGET, finalizando=False, preflight=proof)
    assert not store.directory(child_id(CHANNEL, SESSION, TARGET)).exists()


@pytest.mark.parametrize(
    "scenario", ["wrong-channel", "wrong-id", "multiple", "not-ended", "paginated", "old-is-target"]
)
def test_official_broadcast_parser_refuses_ambiguous_or_wrong_identity(scenario):
    now = datetime.now(UTC)
    source = {
        "broadcast_id": SOURCE,
        "channel_id": CHANNEL,
        "life_cycle_status": "complete",
        "actual_start": (now - timedelta(hours=2)).isoformat(),
        "actual_end": (now - timedelta(minutes=30)).isoformat(),
    }
    target = {
        "id": TARGET,
        "snippet": {
            "channelId": CHANNEL,
            "actualStartTime": (now - timedelta(minutes=28)).isoformat(),
        },
        "status": {"lifeCycleStatus": "live"},
    }
    active = {"items": [target]}
    own = CHANNEL
    if scenario == "wrong-channel":
        own = "UC0000000000000000000000"
    elif scenario == "wrong-id":
        target["id"] = "aaaaaaaaaaa"
    elif scenario == "multiple":
        active["items"].append(dict(target, id="bbbbbbbbbbb"))
    elif scenario == "not-ended":
        source["life_cycle_status"] = "live"
    elif scenario == "paginated":
        active["nextPageToken"] = "another-page"
    elif scenario == "old-is-target":
        target["id"] = SOURCE
    with pytest.raises(RecoveryPendingError):
        validate_broadcast_evidence(
            own, CHANNEL, [source], active, {"source_video_id": SOURCE, "target_video_id": TARGET}
        )


def _crash_child(store, ledger, *, finalized, digest_present=True, expired=False):
    child = create_recovery_child(
        store, ledger, SESSION, TARGET, finalizando=False, preflight=_local_preflight(store, ledger)
    )
    path = Path(child["live_package"])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    issued = datetime.now(UTC) - timedelta(hours=2) if expired else datetime.now(UTC)
    order = "child-fault"
    ledger.register(
        order,
        OwnerOrder(
            channel_id=CHANNEL,
            target=TARGET,
            operations=frozenset({"metadata", "thumbnail"}),
            selection_policy="all_strong",
            schedule_slots=(),
            cost_policy="standard",
            algorithm_versions={"daily_publication": "1"},
            issued_at=issued,
        ),
        package_path=str(path),
        payload_sha256=digest,
        ttl=timedelta(minutes=1) if expired else timedelta(hours=1),
    )
    if finalized:
        ledger.finalize(order)
    child.update(
        live_id=TARGET,
        live_order=order,
        live_result={
            "status": "VERIFIED",
            "video_id": TARGET,
            "live_id": TARGET,
            "metadata_readback_matches": True,
            "thumbnail_readback_matches": True,
            "binding_persisted_before_write": True,
        },
    )
    if digest_present:
        child["live_api_package_sha256"] = digest
    store.save(child)
    return child, digest, order


def test_unfinalized_crash_does_not_report_verified_or_rebind(tmp_path):
    store, ledger = _source(tmp_path)
    original = (store.directory(SESSION) / "daily.json").read_bytes()
    child, digest, order = _crash_child(store, ledger, finalized=False, expired=True)
    runner = CliRunner()
    args = [
        "recover-live",
        "apply",
        "--source-session",
        SESSION,
        "--target-live",
        TARGET,
        "--package-sha256",
        digest,
    ]
    for _ in range(2):
        result = runner.invoke(cli, args, env=_env(tmp_path))
        assert result.exit_code == 2
        payload = json.loads(result.output)
        assert payload["status"] == "PENDING_RECOVERY_READBACK"
        current = store.load(child["session_id"])
        assert current["live_id"] == TARGET and current["live_order"] == order
        assert ledger.load_package(order)[0]["finalized_at"] is None
    assert (store.directory(SESSION) / "daily.json").read_bytes() == original


@pytest.mark.parametrize("digest_present", [False, True])
def test_finalized_crash_requires_exact_durable_digest(tmp_path, digest_present):
    store, ledger = _source(tmp_path)
    child, digest, order = _crash_child(
        store, ledger, finalized=True, digest_present=digest_present
    )
    result = CliRunner().invoke(
        cli,
        [
            "recover-live",
            "apply",
            "--source-session",
            SESSION,
            "--target-live",
            TARGET,
            "--package-sha256",
            digest,
        ],
        env=_env(tmp_path),
    )
    payload = json.loads(result.output)
    if digest_present:
        assert result.exit_code == 0
        assert (
            payload["api_status"] == "VERIFIED" and payload["status"] == "STUDIO_ASSISTED_PENDING"
        )
        assert store.load(child["session_id"])["phase"] == "LIVE_ACTIVE"
    else:
        assert result.exit_code == 2
        assert payload["api_status"] == "HISTORICAL_VERIFIED"
    assert store.load(child["session_id"])["live_order"] == order
