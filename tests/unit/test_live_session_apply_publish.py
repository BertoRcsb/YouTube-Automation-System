"""Tests for the real remote-write paths of `live-session order/apply/publish`.

Uses a fully in-memory fake YouTubeClient (no network, no real OAuth) so the
*orchestration* -- order registration, state machine transitions, gateway
wiring, readback gating -- is exercised end-to-end. It does not and cannot
prove the real YouTube API behaves the same way; that can only be confirmed
against a real channel with real credentials.

The central property under test: `apply`/`publish` cannot write without a
real order_id minted by `live-session order` against the session's own
channel and an unmodified package file. There is no longer any way for
these two commands to build their own `MasterAuthorization`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.live_session import LiveSessionStore, SessionState
from src.interfaces.cli import live_session_commands


@dataclass
class _FakeChannel:
    youtube_channel_id: str


class FakeAsyncYouTubeClient:
    """In-memory stand-in for YouTubeClient's async surface used by the adapter."""

    def __init__(self, channel_id: str, *, fail_processing: bool = False):
        self.channel_id = channel_id
        self.fail_processing = fail_processing
        self._videos: dict[str, dict] = {}
        self._next_id = 0

    async def get_authenticated_channel(self):
        return _FakeChannel(youtube_channel_id=self.channel_id)

    def _new_id(self) -> str:
        self._next_id += 1
        return f"fakevid{self._next_id:04d}"[:11]

    async def upload_video(self, file_path, title, description, tags, **kwargs):
        video_id = self._new_id()
        self._videos[video_id] = {
            "title": title,
            "description": description,
            "tags": list(tags),
            "privacy_status": "private",
            "default_language": kwargs.get("default_language"),
            "default_audio_language": kwargs.get("default_audio_language"),
            "_processing_status": "failed" if self.fail_processing else "succeeded",
        }
        return video_id

    async def get_video_details(self, video_id):
        video = self._videos[video_id]
        return {
            "title": video["title"],
            "description": video["description"],
            "tags": video["tags"],
            "privacy_status": video["privacy_status"],
            "default_language": video.get("default_language"),
            "default_audio_language": video.get("default_audio_language"),
            "thumbnails": video.get("thumbnails", {}),
        }

    async def update_video_metadata(self, video_id, title, description, tags, **kwargs):
        video = self._videos.setdefault(video_id, {"privacy_status": "private"})
        video["title"] = title
        video["description"] = description
        video["tags"] = list(tags)
        return {}

    async def set_thumbnail(self, video_id, image_path):
        self._videos[video_id]["thumbnail_set_from"] = image_path
        url = f"https://thumbnail.invalid/{Path(image_path).name}"
        self._videos[video_id]["thumbnails"] = {"default": {"url": url}}
        return {"items": [{"url": url}]}

    async def schedule_video(self, video_id, publish_at):
        self._videos[video_id]["publish_at"] = publish_at
        return {}

    async def get_video_status(self, video_id):
        return {"processing_status": self._videos[video_id]["_processing_status"]}


@pytest.fixture
def runner():
    return CliRunner()


def _make_session_at(
    tmp_path: Path, session_id: str, channel_id: str, target_state: SessionState, **updates
):
    store = LiveSessionStore(root=tmp_path / "live_sessions")
    store.create(session_id=session_id, channel_id=channel_id, game="Arma Reforger")
    chain = {
        SessionState.READY_FOR_REVIEW: [SessionState.READY_FOR_REVIEW],
        SessionState.LIVE_DETECTED: [SessionState.READY_FOR_REVIEW, SessionState.LIVE_DETECTED],
        SessionState.CLAIMED: [
            SessionState.READY_FOR_REVIEW,
            SessionState.LIVE_DETECTED,
            SessionState.CLAIMED,
        ],
        SessionState.APPLIED: [
            SessionState.READY_FOR_REVIEW,
            SessionState.LIVE_DETECTED,
            SessionState.CLAIMED,
            SessionState.APPLIED,
        ],
        SessionState.VERIFIED: [
            SessionState.READY_FOR_REVIEW,
            SessionState.LIVE_DETECTED,
            SessionState.CLAIMED,
            SessionState.APPLIED,
            SessionState.VERIFIED,
        ],
    }
    for state in chain[target_state]:
        store.transition(session_id, state, **(updates if state == target_state else {}))
    return store


def _register_order(tmp_path, runner, *, session_id, verb, package):
    package_path = tmp_path / f"{session_id}-{verb}-package.json"
    package_path.write_text(json.dumps(package), encoding="utf-8")
    result = runner.invoke(
        live_session_commands.live_session_order_cmd,
        ["--session-id", session_id, "--verb", verb, "--package", str(package_path)],
    )
    assert result.exit_code == 0, result.output
    for line in result.output.splitlines():
        if line.startswith("order_id: "):
            return line.removeprefix("order_id: ")
    raise AssertionError(f"order_id not found in output: {result.output}")


# --- order registration itself -------------------------------------------


def test_order_requires_existing_session(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    package_path = tmp_path / "package.json"
    package_path.write_text(
        json.dumps({"live_video_id": "abc12345678", "title": "t", "description": "d"})
    )
    result = runner.invoke(
        live_session_commands.live_session_order_cmd,
        ["--session-id", "missing", "--verb", "live-ativa", "--package", str(package_path)],
    )
    assert "sessão não encontrada" in result.output


def test_order_rejects_incomplete_package(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    package_path = tmp_path / "package.json"
    package_path.write_text(json.dumps({"title": "t"}))  # missing live_video_id/description
    result = runner.invoke(
        live_session_commands.live_session_order_cmd,
        ["--session-id", "s1", "--verb", "live-ativa", "--package", str(package_path)],
    )
    assert "pacote incompleto" in result.output


def test_order_binds_channel_from_session_not_caller(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "t", "description": "d"},
    )
    ledger = OrderLedger(root=tmp_path / "authority" / "orders")
    record, _ = ledger.load_package(order_id)
    assert record["channel_id"] == "chan1"


def test_apply_cannot_fabricate_authorization_without_an_order(runner, tmp_path, monkeypatch):
    """There is no `--title`/`--description` path left on `apply` at all --
    confirms the self-authorization shape from before is gone, not just
    discouraged."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--yes"],
    )
    assert result.exit_code != 0
    assert "order-id" in result.output.lower() or "order-id" in str(result.exception)


# --- apply -----------------------------------------------------------------


def test_apply_without_yes_is_a_dry_run(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", "whatever"],
    )
    assert "Dry run" in result.output
    assert not (tmp_path / "live_sessions").exists()


def test_apply_requires_live_detected_state(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "t", "description": "d"},
    )
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "requer sessão em LIVE_DETECTED" in result.output


def test_apply_rejects_unknown_order_id(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", "does-not-exist", "--yes"],
    )
    assert "order not found" in result.output


def test_apply_rejects_package_modified_after_order_registered(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    package_path = tmp_path / "pkg.json"
    package_path.write_text(
        json.dumps({"live_video_id": "abc12345678", "title": "t", "description": "d"})
    )
    result = runner.invoke(
        live_session_commands.live_session_order_cmd,
        ["--session-id", "s1", "--verb", "live-ativa", "--package", str(package_path)],
    )
    order_id = next(
        line.removeprefix("order_id: ")
        for line in result.output.splitlines()
        if line.startswith("order_id: ")
    )
    # Owner reviewed one title; someone edits the file afterward.
    package_path.write_text(
        json.dumps({"live_video_id": "abc12345678", "title": "TAMPERED", "description": "d"})
    )

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "changed since the order was issued" in result.output


def test_apply_rejects_channel_mismatch(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "t", "description": "d"},
    )
    monkeypatch.setattr(
        live_session_commands,
        "_build_youtube_client",
        lambda: FakeAsyncYouTubeClient("other_channel"),
    )
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "canal autenticado" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.LIVE_DETECTED


def test_apply_succeeds_and_advances_to_verified(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old",
        "description": "old",
        "tags": [],
        "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={
            "live_video_id": "abc12345678",
            "title": "Nova live épica",
            "description": "Descrição real",
            "tags": ["arma", "ps5"],
        },
    )

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "state: VERIFIED" in result.output
    assert "metadata_readback_matches: True" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.VERIFIED
    assert fake_client._videos["abc12345678"]["title"] == "Nova live épica"

    # The order is finalized: it cannot be replayed for a second write.
    ledger = OrderLedger(root=tmp_path / "authority" / "orders")
    record, _ = ledger.load_package(order_id)
    assert record["finalized_at"] is not None


def test_apply_with_thumbnail_stages_and_sets_it(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old",
        "description": "old",
        "tags": [],
        "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"fake-jpeg-bytes")
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={
            "live_video_id": "abc12345678",
            "title": "T",
            "description": "D",
            "thumbnail_path": str(thumb),
        },
    )

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "thumbnail_readback_matches: True" in result.output
    assert fake_client._videos["abc12345678"]["thumbnail_set_from"] == str(thumb)


def test_apply_cannot_reuse_a_finalized_order(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old",
        "description": "old",
        "tags": [],
        "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "T", "description": "D"},
    )
    first = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert first.exit_code == 0, first.output
    assert "state: VERIFIED" in first.output

    # Someone fast-forwards the session back to LIVE_DETECTED by hand and
    # tries to reuse the same, already-finalized order.
    store = LiveSessionStore(root=tmp_path / "live_sessions")
    manifest = store.load("s1")
    object.__setattr__(manifest, "state", SessionState.LIVE_DETECTED)
    store._write(manifest)

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "already finalized" in result.output


# --- publish -----------------------------------------------------------------


def test_publish_requires_verified_state(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="publicar",
        package={"video_path": str(video), "title": "T", "description": "D"},
    )
    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "requer sessão em VERIFIED" in result.output


def test_publish_succeeds_and_advances_to_published(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.VERIFIED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="publicar",
        package={
            "video_path": str(video),
            "title": "Short épico",
            "description": "D",
            "tags": ["arma"],
        },
    )

    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "state: PUBLISHED" in result.output
    assert "privacy: private" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.PUBLISHED
    assert manifest.live_id is not None
    assert fake_client._videos[manifest.live_id]["title"] == "Short épico"
    assert fake_client._videos[manifest.live_id]["privacy_status"] == "private"


def test_publish_does_not_advance_when_processing_fails(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.VERIFIED)
    fake_client = FakeAsyncYouTubeClient("chan1", fail_processing=True)
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="publicar",
        package={"video_path": str(video), "title": "T", "description": "D"},
    )

    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    assert "ainda não confirmado" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.PUBLISHING


def test_publish_rejects_order_registered_for_live_ativa(runner, tmp_path, monkeypatch):
    """An order minted for `live-ativa` (operations={metadata,thumbnail})
    must not authorize `publish` (operation=upload_private)."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.VERIFIED)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    wrong_order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "T", "description": "D"},
    )
    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        ["--session-id", "s1", "--order-id", wrong_order_id, "--yes"],
    )
    assert "não autoriza 'publish'" in result.output


def test_apply_attestation_file_persists_hash_locally(tmp_path, monkeypatch, runner):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old",
        "description": "old",
        "tags": [],
        "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    order_id = _register_order(
        tmp_path,
        runner,
        session_id="s1",
        verb="live-ativa",
        package={"live_video_id": "abc12345678", "title": "T", "description": "D"},
    )

    runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--order-id", order_id, "--yes"],
    )
    attestation_file = tmp_path / "live_sessions" / "s1" / "remote_attestations.json"
    assert attestation_file.is_file()
    data = json.loads(attestation_file.read_text())
    assert data["abc12345678"]["source_sha256"]
