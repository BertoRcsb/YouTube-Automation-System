"""Tests for the real remote-write paths of `live-session apply`/`publish`.

Uses a fully in-memory fake YouTubeClient (no network, no real OAuth) so the
*orchestration* -- state machine transitions, gateway wiring, readback
gating -- is exercised end-to-end. It does not and cannot prove the real
YouTube API behaves the same way; that can only be confirmed against a real
channel with real credentials.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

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
        }

    async def update_video_metadata(self, video_id, title, description, tags, **kwargs):
        video = self._videos.setdefault(video_id, {"privacy_status": "private"})
        video["title"] = title
        video["description"] = description
        video["tags"] = list(tags)
        return {}

    async def set_thumbnail(self, video_id, image_path):
        self._videos[video_id]["thumbnail_set_from"] = image_path
        return {}

    async def schedule_video(self, video_id, publish_at):
        self._videos[video_id]["publish_at"] = publish_at
        return {}

    async def get_video_status(self, video_id):
        return {"processing_status": self._videos[video_id]["_processing_status"]}


@pytest.fixture
def runner():
    return CliRunner()


def _make_session_at(tmp_path: Path, session_id: str, channel_id: str, target_state: SessionState, **updates):
    store = LiveSessionStore(root=tmp_path / "live_sessions")
    store.create(session_id=session_id, channel_id=channel_id, game="Arma Reforger")
    chain = {
        SessionState.READY_FOR_REVIEW: [SessionState.READY_FOR_REVIEW],
        SessionState.LIVE_DETECTED: [SessionState.READY_FOR_REVIEW, SessionState.LIVE_DETECTED],
        SessionState.CLAIMED: [SessionState.READY_FOR_REVIEW, SessionState.LIVE_DETECTED, SessionState.CLAIMED],
        SessionState.APPLIED: [
            SessionState.READY_FOR_REVIEW, SessionState.LIVE_DETECTED,
            SessionState.CLAIMED, SessionState.APPLIED,
        ],
        SessionState.VERIFIED: [
            SessionState.READY_FOR_REVIEW, SessionState.LIVE_DETECTED,
            SessionState.CLAIMED, SessionState.APPLIED, SessionState.VERIFIED,
        ],
    }
    for state in chain[target_state]:
        store.transition(session_id, state, **(updates if state == target_state else {}))
    return store


def test_apply_without_yes_is_a_dry_run(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--live-video-id", "abc12345678", "--title", "t", "--description", "d"],
    )
    assert "Dry run" in result.output
    assert not (tmp_path / "live_sessions").exists()


def test_apply_requires_live_detected_state(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--live-video-id", "abc12345678", "--title", "t", "--description", "d", "--yes"],
    )
    assert "requer sessão em LIVE_DETECTED" in result.output


def test_apply_rejects_channel_mismatch(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    monkeypatch.setattr(
        live_session_commands, "_build_youtube_client", lambda: FakeAsyncYouTubeClient("other_channel")
    )
    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--live-video-id", "abc12345678", "--title", "t", "--description", "d", "--yes"],
    )
    assert "canal autenticado" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.LIVE_DETECTED


def test_apply_succeeds_and_advances_to_verified(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old", "description": "old", "tags": [], "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        [
            "--session-id", "s1", "--live-video-id", "abc12345678",
            "--title", "Nova live épica", "--description", "Descrição real", "--tags", "arma,ps5",
            "--yes",
        ],
    )
    assert "state: VERIFIED" in result.output
    assert "metadata_readback_matches: True" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.VERIFIED
    assert fake_client._videos["abc12345678"]["title"] == "Nova live épica"


def test_apply_with_thumbnail_stages_and_sets_it(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old", "description": "old", "tags": [], "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"fake-jpeg-bytes")

    result = runner.invoke(
        live_session_commands.live_session_apply_cmd,
        [
            "--session-id", "s1", "--live-video-id", "abc12345678",
            "--title", "T", "--description", "D", "--thumbnail-path", str(thumb), "--yes",
        ],
    )
    assert "thumbnail_readback_matches: True" in result.output
    assert fake_client._videos["abc12345678"]["thumbnail_set_from"] == str(thumb)


def test_publish_requires_verified_state(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.READY_FOR_REVIEW)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")
    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        [
            "--session-id", "s1", "--video-path", str(video),
            "--title", "T", "--description", "D", "--yes",
        ],
    )
    assert "requer sessão em VERIFIED" in result.output


def test_publish_succeeds_and_advances_to_published(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.VERIFIED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fake-video-bytes")

    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        [
            "--session-id", "s1", "--video-path", str(video),
            "--title", "Short épico", "--description", "D", "--tags", "arma", "--yes",
        ],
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

    result = runner.invoke(
        live_session_commands.live_session_publish_cmd,
        [
            "--session-id", "s1", "--video-path", str(video),
            "--title", "T", "--description", "D", "--yes",
        ],
    )
    assert "ainda não confirmado" in result.output
    manifest = LiveSessionStore(root=tmp_path / "live_sessions").load("s1")
    assert manifest.state == SessionState.PUBLISHING


def test_apply_attestation_file_persists_hash_locally(tmp_path, monkeypatch, runner):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    _make_session_at(tmp_path, "s1", "chan1", SessionState.LIVE_DETECTED)
    fake_client = FakeAsyncYouTubeClient("chan1")
    fake_client._videos["abc12345678"] = {
        "title": "old", "description": "old", "tags": [], "privacy_status": "private",
    }
    monkeypatch.setattr(live_session_commands, "_build_youtube_client", lambda: fake_client)

    runner.invoke(
        live_session_commands.live_session_apply_cmd,
        ["--session-id", "s1", "--live-video-id", "abc12345678", "--title", "T", "--description", "D", "--yes"],
    )
    attestation_file = tmp_path / "live_sessions" / "s1" / "remote_attestations.json"
    assert attestation_file.is_file()
    data = json.loads(attestation_file.read_text())
    assert data["abc12345678"]["source_sha256"]
