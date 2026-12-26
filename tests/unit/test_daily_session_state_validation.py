from pathlib import Path

import pytest

from src.application.services.daily_session_store import (
    DailySessionError,
    DailySessionStore,
    read_json,
)


def test_daily_json_requires_an_object(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text('["not an object"]', encoding="utf-8")
    with pytest.raises(DailySessionError, match="Documento JSON inválido"):
        read_json(path)
    path.write_text('{"session_id": "ok"}', encoding="utf-8")
    assert read_json(path) == {"session_id": "ok"}


@pytest.mark.parametrize("session_id", [None, 12, "../outside", "/absolute"])
def test_daily_state_session_id_is_validated(tmp_path: Path, session_id: object) -> None:
    store = DailySessionStore(root=tmp_path / "storage", channel_id="local-channel")
    with pytest.raises(DailySessionError):
        store.session_id_from_state({"session_id": session_id})


def test_daily_state_session_id_refuses_symlink(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (storage / "session").symlink_to(outside, target_is_directory=True)
    store = DailySessionStore(root=storage, channel_id="local-channel")
    with pytest.raises(DailySessionError, match="fora do armazenamento autorizado"):
        store.session_id_from_state({"session_id": "session"})
    assert outside.is_dir()
    assert store.session_id_from_state({"session_id": "valid-session"}) == "valid-session"
