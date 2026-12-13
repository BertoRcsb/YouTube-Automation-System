"""Tests for live session CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.application.services.live_session import (
    LiveSessionStore,
    SessionState,
)
from src.interfaces.cli.main import cli


@pytest.fixture
def cli_runner():
    """Provide a Click CLI runner."""
    return CliRunner()


@pytest.fixture
def isolated_storage(tmp_path, monkeypatch):
    """Set STORAGE_PATH to a temporary directory."""
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_PATH", str(storage_root))
    return storage_root


def test_live_session_start_creates_session(cli_runner, isolated_storage):
    """live-session start creates a new session and prints confirmation."""
    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "start",
            "--session-id",
            "test-session-1",
            "--channel-id",
            "UC_test_channel",
            "--game",
            "Arma Reforger",
        ],
    )

    assert result.exit_code == 0
    assert "session_id: test-session-1" in result.output
    assert "channel_id: UC_test_channel" in result.output
    assert "game: Arma Reforger" in result.output
    assert "state: PREPARED" in result.output

    # Verify manifest was written to disk
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    manifest = store.load("test-session-1")
    assert manifest.session_id == "test-session-1"
    assert manifest.channel_id == "UC_test_channel"
    assert manifest.game == "Arma Reforger"
    assert manifest.state == SessionState.PREPARED


def test_live_session_start_existing_session_fails_gracefully(cli_runner, isolated_storage):
    """live-session start on existing session prints error without traceback."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    store.create(
        session_id="existing-session",
        channel_id="UC_test",
        game="Arma",
    )

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "start",
            "--session-id",
            "existing-session",
            "--channel-id",
            "UC_test",
            "--game",
            "Arma",
        ],
    )

    # Should exit with code 0 (no traceback), but print error message
    assert result.exit_code == 0
    assert "session already exists" in result.output


def test_live_session_status_nonexistent_session(cli_runner):
    """live-session status on nonexistent session prints expected message."""
    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "status",
            "--session-id",
            "nonexistent",
        ],
    )

    assert result.exit_code == 0
    assert "sessão não encontrada: nonexistent" in result.output


def test_live_session_status_after_start(cli_runner, isolated_storage):
    """live-session status after start shows PREPARED state."""
    # Create session
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    store.create(
        session_id="status-test",
        channel_id="UC_test",
        game="Arma",
    )

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "status",
            "--session-id",
            "status-test",
        ],
    )

    assert result.exit_code == 0
    assert "state: PREPARED" in result.output
    assert "session_id: status-test" in result.output
    assert "event_count: 0" in result.output


def test_live_session_mark_short_requires_capturing_state(cli_runner, isolated_storage):
    """live-session mark-short in PREPARED state prints blocking message."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    store.create(
        session_id="mark-test-1",
        channel_id="UC_test",
        game="Arma",
    )

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "mark-short",
            "--session-id",
            "mark-test-1",
        ],
    )

    assert result.exit_code == 0
    assert "mark-short requer sessão em captura (estado atual: PREPARED)" in result.output

    # Verify no short_marks directory was created
    marks_dir = isolated_storage / "live_sessions" / "mark-test-1" / "short_marks"
    assert not marks_dir.exists()


def test_live_session_mark_short_in_capturing_state(cli_runner, isolated_storage):
    """live-session mark-short in CAPTURING state creates evidence file."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    manifest = store.create(
        session_id="mark-test-2",
        channel_id="UC_test",
        game="Arma",
    )

    # Transition to CAPTURING state
    # Path: PREPARED -> READY_FOR_REVIEW -> LIVE_DETECTED -> CAPTURING
    manifest = store.transition(manifest.session_id, SessionState.READY_FOR_REVIEW)
    manifest = store.transition(manifest.session_id, SessionState.LIVE_DETECTED)
    manifest = store.transition(manifest.session_id, SessionState.CAPTURING)

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "mark-short",
            "--session-id",
            "mark-test-2",
        ],
    )

    assert result.exit_code == 0
    assert "marked:" in result.output
    assert "mark_" in result.output
    assert ".json" in result.output

    # Verify evidence file exists and has correct content
    marks_dir = isolated_storage / "live_sessions" / "mark-test-2" / "short_marks"
    assert marks_dir.exists()
    mark_files = list(marks_dir.glob("mark_*.json"))
    assert len(mark_files) == 1

    evidence = json.loads(mark_files[0].read_text())
    assert evidence["session_id"] == "mark-test-2"
    assert evidence["window_seconds"] == 300
    assert "marked_at" in evidence


def test_live_session_mark_short_in_live_detected_state(cli_runner, isolated_storage):
    """live-session mark-short in LIVE_DETECTED state creates evidence file."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    manifest = store.create(
        session_id="mark-test-3",
        channel_id="UC_test",
        game="Arma",
    )

    # Transition to LIVE_DETECTED state
    # Path: PREPARED -> READY_FOR_REVIEW -> LIVE_DETECTED
    manifest = store.transition(manifest.session_id, SessionState.READY_FOR_REVIEW)
    manifest = store.transition(manifest.session_id, SessionState.LIVE_DETECTED)

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "mark-short",
            "--session-id",
            "mark-test-3",
        ],
    )

    assert result.exit_code == 0
    assert "marked:" in result.output

    # Verify evidence file was created
    marks_dir = isolated_storage / "live_sessions" / "mark-test-3" / "short_marks"
    assert marks_dir.exists()
    mark_files = list(marks_dir.glob("mark_*.json"))
    assert len(mark_files) == 1


def test_live_session_acknowledge_success_not_published(cli_runner, isolated_storage):
    """live-session acknowledge-success fails if not in PUBLISHED state."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    store.create(
        session_id="ack-test-1",
        channel_id="UC_test",
        game="Arma",
    )

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "acknowledge-success",
            "--session-id",
            "ack-test-1",
            "--message",
            "Success!",
        ],
    )

    assert result.exit_code == 0
    assert "success acknowledgement requires PUBLISHED state" in result.output


def test_live_session_acknowledge_success_from_published(cli_runner, isolated_storage):
    """live-session acknowledge-success from PUBLISHED transitions to OWNER_CONFIRMED."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    manifest = store.create(
        session_id="ack-test-2",
        channel_id="UC_test",
        game="Arma",
    )

    # Transition to PUBLISHED state
    # Path: PREPARED -> READY_FOR_REVIEW -> LIVE_DETECTED -> CLAIMED -> APPLIED ->
    #       VERIFIED -> PUBLISHING -> PUBLISHED
    manifest = store.transition(manifest.session_id, SessionState.READY_FOR_REVIEW)
    manifest = store.transition(manifest.session_id, SessionState.LIVE_DETECTED)
    manifest = store.transition(manifest.session_id, SessionState.CLAIMED)
    manifest = store.transition(manifest.session_id, SessionState.APPLIED)
    manifest = store.transition(manifest.session_id, SessionState.VERIFIED)
    manifest = store.transition(manifest.session_id, SessionState.PUBLISHING)
    manifest = store.transition(manifest.session_id, SessionState.PUBLISHED)

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "acknowledge-success",
            "--session-id",
            "ack-test-2",
            "--message",
            "Successfully published!",
        ],
    )

    assert result.exit_code == 0
    assert "state: OWNER_CONFIRMED" in result.output
    assert "owner_success_ack:" in result.output

    # Verify state in store
    updated_manifest = store.load("ack-test-2")
    assert updated_manifest.state == SessionState.OWNER_CONFIRMED
    assert updated_manifest.owner_success_ack is not None


def test_live_session_mark_short_includes_window_boundaries(cli_runner, isolated_storage):
    """live-session mark-short includes explicit window_start_seconds and window_end_seconds."""
    store = LiveSessionStore(root=isolated_storage / "live_sessions")
    manifest = store.create(
        session_id="mark-window-test",
        channel_id="UC_test",
        game="Arma",
    )

    # Transition to CAPTURING state
    manifest = store.transition(manifest.session_id, SessionState.READY_FOR_REVIEW)
    manifest = store.transition(manifest.session_id, SessionState.LIVE_DETECTED)
    manifest = store.transition(manifest.session_id, SessionState.CAPTURING)

    result = cli_runner.invoke(
        cli,
        [
            "live-session",
            "mark-short",
            "--session-id",
            "mark-window-test",
        ],
    )

    assert result.exit_code == 0

    # Verify evidence file contains window boundaries
    marks_dir = isolated_storage / "live_sessions" / "mark-window-test" / "short_marks"
    mark_files = list(marks_dir.glob("mark_*.json"))
    assert len(mark_files) == 1

    evidence = json.loads(mark_files[0].read_text())
    assert evidence["session_id"] == "mark-window-test"
    assert evidence["window_seconds"] == 300
    assert "marked_at" in evidence
    # New fields: window boundaries (relative to marked_at)
    assert evidence["window_start_seconds"] == -300
    assert evidence["window_end_seconds"] == 0
