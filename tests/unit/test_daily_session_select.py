from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.daily_session_store import DailySessionError, DailySessionStore

CHANNEL = "canal-teste"


def _write(root, session_id, *, created_ago, ended=False, status=None, phase=None):
    created = datetime.now(UTC) - created_ago
    state = {
        "session_id": session_id,
        "channel_id": CHANNEL,
        "date": created.date().isoformat(),
        "created_at": created.isoformat(),
        "candidates": {},
        "phase": phase or ("LIVE_FINISHED" if ended else "PREPARED"),
    }
    if ended:
        state["ended_at"] = (created + timedelta(hours=3)).isoformat()
    if status:
        state["status"] = status
    directory = root / session_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "daily.json").write_text(json.dumps(state), encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return DailySessionStore(root=tmp_path, channel_id=CHANNEL)


def test_session_finish_recoverable_newer_beats_old_active(store, tmp_path):
    _write(tmp_path, "2026-12-05-3", created_ago=timedelta(days=7))
    _write(
        tmp_path,
        "2026-12-11-1",
        created_ago=timedelta(days=1),
        ended=True,
        status="FAILED_RECOVERABLE",
        phase="LIVE_FINISHED",
    )

    assert store.select(None, purpose="finish") == "2026-12-11-1"


def test_session_finish_without_recoverable_picks_newest_open(store, tmp_path):
    _write(tmp_path, "sessao-antiga", created_ago=timedelta(hours=5))
    _write(tmp_path, "sessao-nova", created_ago=timedelta(hours=1))
    _write(tmp_path, "sessao-encerrada", created_ago=timedelta(minutes=10), ended=True)

    assert store.select(None, purpose="finish") == "sessao-nova"


def test_session_finish_old_chosen_session_raises(store, tmp_path):
    _write(tmp_path, "sessao-esquecida", created_ago=timedelta(days=5))

    with pytest.raises(DailySessionError) as error:
        store.select(None, purpose="finish")

    message = str(error.value)
    assert "5 dias atrás" in message
    assert "sessao-esquecida" in message
    assert "--session-id" in message


def test_session_finish_explicit_session_id_wins(store, tmp_path):
    _write(tmp_path, "2026-12-05-3", created_ago=timedelta(days=7))
    _write(
        tmp_path,
        "2026-12-11-1",
        created_ago=timedelta(days=1),
        ended=True,
        status="FAILED_RECOVERABLE",
        phase="LIVE_FINISHED",
    )

    assert store.select("2026-12-05-3", purpose="finish") == "2026-12-05-3"
