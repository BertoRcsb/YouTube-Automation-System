"""Testes da ordem permanente de melhoria contínua (spec 017)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from src.application.services.standing_order import (
    DEFAULT_LIMITS,
    DEFAULT_SCOPE,
    FORBIDDEN,
    SHADOW_DAYS,
    SP_TZ,
    StandingOrderStore,
    _digest,
)

T0 = datetime(2026, 12, 11, 10, 0, tzinfo=SP_TZ)


class FakeClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now = self.now + timedelta(**kwargs)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store(tmp_path, clock) -> StandingOrderStore:
    return StandingOrderStore(base=tmp_path / "standing", clock=clock)


def _authorized_past_shadow(store, clock, **kwargs) -> dict:
    record = store.authorize(**kwargs)
    clock.advance(days=SHADOW_DAYS + 1)
    return record


def _json_files(store) -> list:
    return sorted(p for p in store.base.glob("*.json"))


def test_authorize_and_read_back(store, clock):
    record = store.authorize()

    active = store.active()
    assert active is not None
    assert active["id"] == record["id"]
    assert active["scope"] == list(DEFAULT_SCOPE)
    assert active["limits"] == DEFAULT_LIMITS
    assert active["paused"] is False
    assert active["created_by"] == "owner"
    assert datetime.fromisoformat(active["valid_until"]) == T0 + timedelta(days=30)
    assert datetime.fromisoformat(active["shadow_until"]) == T0 + timedelta(days=SHADOW_DAYS)
    assert active["sha256"] == _digest(active)
    assert (store.base / f"{record['id']}.json").is_file()


@pytest.mark.parametrize("item", FORBIDDEN)
def test_forbidden_scope_is_refused(store, item):
    with pytest.raises(ValueError):
        store.authorize(scope=("metadata", item))
    assert store.active() is None


def test_scope_outside_default_is_refused(store):
    with pytest.raises(ValueError):
        store.authorize(scope=("metadata", "description_video"))


@pytest.mark.parametrize("bad", [2.5, 0, -1, True, "5"])
def test_non_positive_or_non_integer_limit_is_refused(store, bad):
    with pytest.raises(ValueError):
        store.authorize(limits={"covers_per_day": bad})
    assert _json_files(store) == []


def test_tampered_file_invalidates_order(store, clock):
    record = store.authorize()
    path = store.base / f"{record['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["limits"]["covers_per_day"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")

    assert store.active() is None
    assert "adulter" in store.last_problem
    allowed, reason = store.check("cover", video_id="v1", video_age_days=10)
    assert allowed is False
    assert "adulter" in reason


def test_expired_order_is_not_active(store, clock):
    store.authorize()
    clock.advance(days=31)

    assert store.active() is None
    assert store.last_problem == "ordem vencida"
    allowed, _ = store.check("channel")
    assert allowed is False


def test_pause_and_resume(store, clock):
    record = store.authorize()
    clock.advance(days=SHADOW_DAYS + 1)
    assert store.active() is not None

    paused = store.pause(reason="teste")
    assert paused["paused"] is True
    assert paused["pause_reason"] == "teste"
    assert paused["paused_at"]
    assert store.active() is None
    data = json.loads((store.base / f"{record['id']}.json").read_text(encoding="utf-8"))
    assert data["sha256"] == _digest(data)

    resumed = store.resume()
    assert resumed["paused"] is False
    assert store.active() is not None


def test_resume_refused_when_order_expired(store, clock):
    store.authorize()
    store.pause(reason="pausa")
    clock.advance(days=31)

    with pytest.raises(ValueError):
        store.resume()


def test_shadow_refuses_everything_then_releases(store, clock):
    store.authorize()

    assert store.is_shadow() is True
    allowed, reason = store.check("metadata", video_id="v1", video_age_days=10)
    assert allowed is False
    assert "sombra" in reason
    allowed, reason = store.check("channel")
    assert allowed is False
    assert "sombra" in reason

    clock.advance(days=SHADOW_DAYS)
    assert store.is_shadow() is False
    allowed, _ = store.check("metadata", video_id="v1", video_age_days=10)
    assert allowed is True


def test_out_of_scope_action_refused(store, clock):
    _authorized_past_shadow(store, clock, scope=("metadata",))

    allowed, reason = store.check("cover", video_id="v1", video_age_days=10)
    assert allowed is False
    assert "fora do escopo" in reason


def test_daily_metadata_cap_counts_distinct_videos(store, clock):
    _authorized_past_shadow(store, clock)

    # v1 aparece duas vezes no mesmo dia e conta uma vez só.
    store.record_use("metadata", video_id="v1")
    store.record_use("metadata", video_id="v1")
    assert store.check("metadata", video_id="v2", video_age_days=10)[0] is True
    store.record_use("metadata", video_id="v2")
    assert store.check("metadata", video_id="v3", video_age_days=10)[0] is True
    store.record_use("metadata", video_id="v3")

    allowed, reason = store.check("metadata", video_id="v4", video_age_days=10)
    assert allowed is False
    assert "metadados" in reason
    assert store.usage_today()["metadata_videos"] == 3


def test_daily_cover_cap_is_five(store, clock):
    _authorized_past_shadow(store, clock)

    for number in range(1, 6):
        assert store.check("cover", video_id=f"v{number}", video_age_days=10)[0] is True
        store.record_use("cover", video_id=f"v{number}")

    allowed, reason = store.check("cover", video_id="v6", video_age_days=10)
    assert allowed is False
    assert "capas" in reason


def test_title_changes_once_per_video(store, clock):
    _authorized_past_shadow(store, clock, valid_days=60)
    store.record_use("title", video_id="v1")

    clock.advance(days=40)
    allowed, reason = store.check("title", video_id="v1", video_age_days=60)
    assert allowed is False
    assert "título já trocado" in reason

    assert store.check("title", video_id="v2", video_age_days=60)[0] is True


def test_rest_period_is_28_days(store, clock):
    _authorized_past_shadow(store, clock, valid_days=60)
    store.record_use("metadata", video_id="v1")

    clock.advance(days=27)
    allowed, reason = store.check("metadata", video_id="v1", video_age_days=50)
    assert allowed is False
    assert "descanso" in reason

    clock.advance(days=1)
    assert store.check("metadata", video_id="v1", video_age_days=50)[0] is True


def test_minimum_video_age_is_seven_days(store, clock):
    _authorized_past_shadow(store, clock)

    allowed, reason = store.check("metadata", video_id="v1", video_age_days=6)
    assert allowed is False
    assert "mínimo" in reason
    assert store.check("metadata", video_id="v1", video_age_days=7)[0] is True


def test_unknown_video_age_is_refused(store, clock):
    _authorized_past_shadow(store, clock)

    allowed, reason = store.check("metadata", video_id="v1", video_age_days=None)
    assert allowed is False
    assert "idade desconhecida" in reason


def test_studio_experiment_video_is_refused(store, clock):
    _authorized_past_shadow(store, clock)

    allowed, reason = store.check(
        "cover", video_id="v1", video_age_days=10, in_studio_experiment=True
    )
    assert allowed is False
    assert "Studio" in reason


def test_channel_once_per_day(store, clock):
    _authorized_past_shadow(store, clock)

    assert store.check("channel")[0] is True
    store.record_use("channel")
    allowed, reason = store.check("channel")
    assert allowed is False
    assert "canal" in reason

    clock.advance(days=1)
    assert store.check("channel")[0] is True


def test_new_authorization_supersedes_previous(store, clock):
    first = store.authorize()
    clock.advance(days=1)
    second = store.authorize()

    assert store.active()["id"] == second["id"]
    old = json.loads((store.base / f"{first['id']}.json").read_text(encoding="utf-8"))
    assert old["superseded_by"] == second["id"]
    assert old["sha256"] == _digest(old)


def test_usage_log_has_one_line_per_record_use(store, clock):
    store.record_use("metadata", video_id="v1")
    store.record_use("channel")

    lines = (store.base / "usage.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert first["action"] == "metadata"
    assert first["video_id"] == "v1"
    assert second["action"] == "channel"
    assert second["video_id"] is None
    assert first["ts"]


def test_record_use_rejects_unknown_action(store):
    with pytest.raises(ValueError):
        store.record_use("visibility", video_id="v1")
