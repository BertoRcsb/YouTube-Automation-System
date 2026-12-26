import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from src.application.services.daily_short_capacity import (
    BERTO_EDITORIAL_CHANNEL_ID,
    prepare_one_daily_short,
)


class Store:
    channel_id = BERTO_EDITORIAL_CHANNEL_ID

    def __init__(self, root):
        self.root = root
        self.sessions = {
            key: {
                "session_id": key,
                "channel_id": self.channel_id,
                "ended_at": "2026-12-25T20:00:00+00:00",
                "candidates": {},
            }
            for key in ("A", "B", "C")
        }

    def load(self, key):
        return self.sessions[key]

    def all(self):
        return list(self.sessions.values())


class Workflow:
    def __init__(self, root):
        self.store = Store(root)
        self.calls = []

    def prepare_media(self, key, **kwargs):
        assert kwargs["shorts_limit"] == 1
        self.calls.append(key)
        media = self.store.root / (key + ".mp4")
        media.write_bytes(key.encode())
        row = {
            "candidate_id": key,
            "kind": "shorts",
            "video_path": str(media),
            "video_sha256": hashlib.sha256(key.encode()).hexdigest(),
            "report": {"status": "REVIEW_REQUIRED"},
        }
        self.store.load(key)["candidates"][key] = row
        return {"formats": {"shorts": {"status": "REVIEW_REQUIRED", "candidates": [row]}}}


BEFORE = datetime(2026, 12, 26, 2, 59, tzinfo=UTC)
AFTER = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)


def test_two_sessions_concurrent_and_brt_midnight(tmp_path):
    wf = Workflow(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda key: prepare_one_daily_short(wf, key, now=BEFORE), ("A", "B"))
        )
    assert len(wf.calls) == 1
    assert sum(r.get("status") == "LIMITE_DIARIO_SHORT" for r in results) == 1
    assert prepare_one_daily_short(wf, wf.calls[0], now=AFTER)["formats"]["shorts"]
    assert len(wf.calls) == 1  # replay returns exact selection, no rerender
    assert prepare_one_daily_short(wf, "C", now=AFTER)["formats"]["shorts"]
    assert len(wf.calls) == 2


def test_failed_claim_stays_reserved(tmp_path):
    wf = Workflow(tmp_path)

    def interrupted(*args, **kwargs):
        raise RuntimeError("Interrupted")

    wf.prepare_media = interrupted
    with pytest.raises(RuntimeError, match="Interrupted"):
        prepare_one_daily_short(wf, "A", now=BEFORE)
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"


def test_interrupted_keyless_claim_blocks_replay_even_with_empty_selection(tmp_path):
    wf = Workflow(tmp_path)

    def interrupted(*args, **kwargs):
        raise RuntimeError("Interrupted before candidate persistence")

    wf.prepare_media = interrupted
    with pytest.raises(RuntimeError, match="Interrupted"):
        prepare_one_daily_short(wf, "A", now=BEFORE)

    def empty(*args, **kwargs):
        pytest.fail("A replay of an incomplete claim must never prepare media")

    wf.prepare_media = empty
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"
    assert prepare_one_daily_short(wf, "C", now=AFTER)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert not wf.store.load("A")["candidates"]


def test_previous_day_keyless_claim_blocks_without_any_replay(tmp_path):
    wf = Workflow(tmp_path)
    render = wf.prepare_media

    def interrupted(*args, **kwargs):
        raise RuntimeError("Interrupted")

    wf.prepare_media = interrupted
    with pytest.raises(RuntimeError, match="Interrupted"):
        prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.prepare_media = render
    assert prepare_one_daily_short(wf, "B", now=AFTER)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert not wf.calls
    assert not wf.store.load("A")["candidates"]


def test_previous_day_claim_missing_candidate_blocks_new_selection(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.store.load("A")["candidates"].clear()
    assert prepare_one_daily_short(wf, "B", now=AFTER)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert wf.calls == ["A"]


def test_existing_schedule_outside_fixed_slots_counts(tmp_path):
    wf = Workflow(tmp_path)
    wf.store.load("A")["candidates"]["old"] = {
        "kind": "shorts",
        "release": {"publish_at": "2026-12-25T16:43:00-03:00"},
    }
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"
    assert not wf.calls


def test_multiple_owner_intervals_are_not_rendered(tmp_path):
    wf = Workflow(tmp_path)
    wf.store.load("A")["context"] = {"owner_segments": [{}, {}]}
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "APENAS_UM_TRECHO_DO_DONO"
    assert not wf.calls


def test_changed_candidate_requires_reconciliation(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.store.load("A")["candidates"]["A"]["video_sha256"] = "changed"
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "RESERVA_REQUER_RECONCILIACAO"


def test_legacy_promotion_is_blocked_before_any_remote_call(tmp_path):
    from src.application.services.daily_session_store import DailySessionError, DailySessionStore
    from src.application.services.daily_workflow import DailyWorkflow

    store = DailySessionStore(tmp_path, BERTO_EDITORIAL_CHANNEL_ID)
    session_id = store.prepare_id("legacy-promotion", game="Arma Reforger", platform="PS5")
    state_path = store.directory(session_id) / "daily.json"
    before = state_path.read_bytes()
    # Real local workflow; intentionally no remote adapters or credentials.
    wf = DailyWorkflow(store, read_client=None, emit=None)
    with pytest.raises(DailySessionError, match="inventario remoto"):
        wf.publish(
            session_id,
            publication=None,
            kinds=("shorts",),
            privacy="public",
            publish_at=None,
            required_studio=(),
        )
    assert state_path.read_bytes() == before
    assert not (store.root / ".publication-schedule.lock").exists()


def test_explicit_reopen_replaces_unreviewed_local_candidate(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    prepare_one_daily_short(wf, "A", now=BEFORE, reopen=True)
    assert wf.calls == ["A", "A"]
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"


def test_explicit_empty_selection_releases_slot(tmp_path):
    wf = Workflow(tmp_path)
    render = wf.prepare_media
    wf.prepare_media = lambda *a, **kw: {
        "formats": {
            "shorts": {
                "status": "SEM_TRECHOS_ELEG\u00cdVEIS",
                "candidates": [],
            }
        }
    }
    prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.prepare_media = render
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["formats"]["shorts"]


@pytest.mark.parametrize(
    "legacy",
    [
        {"existing_video_id": "ABCDEFGHIJK"},
        {"result": {"status": "VERIFIED"}},
        {"release": {"publish_at": "2026-12-25T17:00:00-03:00"}},
        {"video_path": "legacy.mp4"},
    ],
)
def test_current_session_preledger_candidate_never_rerenders(tmp_path, legacy):
    wf = Workflow(tmp_path)
    wf.store.load("A")["candidates"]["old"] = {"kind": "shorts", **legacy}
    result = prepare_one_daily_short(wf, "A", now=BEFORE, reopen=True)
    assert result["status"] == "FILA_LOCAL_REQUER_RECONCILIACAO"
    assert not wf.calls


@pytest.mark.parametrize("field", ["published_at", "verified_at", "receipt_at"])
def test_remote_receipt_day_not_live_end_date(tmp_path, field):
    wf = Workflow(tmp_path)
    wf.store.load("A")["ended_at"] = "2026-12-24T20:00:00+00:00"
    wf.store.load("A")["candidates"]["old"] = {
        "kind": "shorts",
        "result": {
            "status": "VERIFIED",
            "video_id": "ABCDEFGHIJK",
            field: "2026-12-25T17:00:00-03:00",
        },
    }
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"
    assert not wf.calls


def test_unknown_remote_date_blocks_even_on_different_day(tmp_path):
    wf = Workflow(tmp_path)
    wf.store.load("A")["candidates"]["old"] = {
        "kind": "shorts",
        "existing_video_id": "ABCDEFGHIJK",
    }
    assert (
        prepare_one_daily_short(wf, "B", now=AFTER)["status"] == "FILA_LOCAL_REQUER_RECONCILIACAO"
    )
    assert not wf.calls


def test_empty_reopen_preserves_uncertain_claim_when_stale_candidate_remains(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    render = wf.prepare_media
    wf.prepare_media = lambda *a, **kw: {
        "formats": {
            "shorts": {
                "status": "SEM_TRECHOS_ELEGÍVEIS",
                "candidates": [],
            }
        }
    }
    assert (
        prepare_one_daily_short(wf, "A", now=BEFORE, reopen=True)["status"]
        == "RESERVA_REQUER_RECONCILIACAO"
    )
    wf.prepare_media = render
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "LIMITE_DIARIO_SHORT"
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert wf.calls == ["A"]


def test_artifact_bytes_and_path_are_verified_on_replay(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    media = tmp_path / "A.mp4"
    media.write_bytes(b"tampered")
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    media.write_bytes(b"A")
    changed_path = tmp_path / "different.mp4"
    changed_path.write_bytes(b"A")
    wf.store.load("A")["candidates"]["A"]["video_path"] = str(changed_path)
    assert prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "RESERVA_REQUER_RECONCILIACAO"
    assert wf.calls == ["A"]


def test_owner_interval_change_requires_explicit_reopen(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.store.load("A")["context"] = {"owner_segments": [{"start": 10, "end": 25}]}
    assert (
        prepare_one_daily_short(wf, "A", now=BEFORE)["status"] == "TRECHO_DO_DONO_REQUER_REABERTURA"
    )
    assert wf.calls == ["A"]
    assert prepare_one_daily_short(wf, "A", now=BEFORE, reopen=True)["formats"]["shorts"]
    assert wf.calls == ["A", "A"]


def test_rollback_after_later_observation_is_blocked(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    prepare_one_daily_short(wf, "A", now=AFTER)
    assert prepare_one_daily_short(wf, "B", now=BEFORE)["status"] == "RELOGIO_REQUER_RECONCILIACAO"
    assert wf.calls == ["A"]


def test_clock_sampled_after_lock_is_acquired(tmp_path, monkeypatch):
    from contextlib import contextmanager

    from src.application.services import daily_short_capacity as capacity

    wf = Workflow(tmp_path)
    held = False
    original_lock = capacity.file_lock

    @contextmanager
    def lock(path):
        nonlocal held
        with original_lock(path):
            held = True
            yield

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert held
            return AFTER

    monkeypatch.setattr(capacity, "file_lock", lock)
    monkeypatch.setattr(capacity, "datetime", Clock)
    prepare_one_daily_short(wf, "A")
    assert wf.calls == ["A"]
    assert prepare_one_daily_short(wf, "B", now=AFTER)["status"] == "LIMITE_DIARIO_SHORT"


def test_cached_claim_with_remote_order_is_not_reopened(tmp_path):
    wf = Workflow(tmp_path)
    prepare_one_daily_short(wf, "A", now=BEFORE)
    wf.store.load("A")["candidates"]["A"]["existing_video_id"] = "ABCDEFGHIJK"
    assert (
        prepare_one_daily_short(wf, "A", now=BEFORE, reopen=True)["status"]
        == "RESERVA_REQUER_RECONCILIACAO"
    )
    assert wf.calls == ["A"]
