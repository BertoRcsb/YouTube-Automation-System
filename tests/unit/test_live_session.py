"""Comprehensive tests for LiveSessionStore and LiveSessionManifest.

Tests cover the state machine behavior, persistence, validation, and
edge cases for durable live session management.
"""

import hashlib
import json
from datetime import UTC, datetime

import pytest

from src.application.services.live_session import (
    LiveSessionManifest,
    LiveSessionStore,
    SessionError,
    SessionState,
)


class TestLiveSessionManifestValidation:
    """Test LiveSessionManifest validation in __post_init__."""

    def test_valid_manifest_creation(self, tmp_path):
        """Valid manifest with minimal fields should succeed."""
        manifest = LiveSessionManifest(
            session_id="valid_session_1",
            channel_id="ch123",
            game="Arma Reforger",
            created_at=datetime.now(UTC).isoformat(),
        )
        assert manifest.session_id == "valid_session_1"
        assert manifest.state == SessionState.PREPARED

    def test_session_id_invalid_starts_with_underscore(self):
        """Session ID starting with underscore should fail."""
        with pytest.raises(SessionError, match="safe path component"):
            LiveSessionManifest(
                session_id="_invalid",
                channel_id="ch123",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_session_id_invalid_with_slash(self):
        """Session ID containing slash should fail."""
        with pytest.raises(SessionError, match="safe path component"):
            LiveSessionManifest(
                session_id="invalid/session",
                channel_id="ch123",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_session_id_invalid_with_space(self):
        """Session ID containing space should fail."""
        with pytest.raises(SessionError, match="safe path component"):
            LiveSessionManifest(
                session_id="invalid session",
                channel_id="ch123",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_session_id_valid_with_underscores_dots_dashes(self):
        """Session ID with valid characters (_, ., -) should succeed."""
        manifest = LiveSessionManifest(
            session_id="valid_session.1-beta",
            channel_id="ch123",
            game="Arma",
            created_at=datetime.now(UTC).isoformat(),
        )
        assert manifest.session_id == "valid_session.1-beta"

    def test_channel_id_empty_raises_error(self):
        """Empty channel_id should fail."""
        with pytest.raises(SessionError, match="channel_id is required"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_channel_id_whitespace_only_raises_error(self):
        """Whitespace-only channel_id should fail."""
        with pytest.raises(SessionError, match="channel_id is required"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="   ",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_game_empty_raises_error(self):
        """Empty game should fail."""
        with pytest.raises(SessionError, match="game is required"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="ch123",
                game="",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_game_whitespace_only_raises_error(self):
        """Whitespace-only game should fail."""
        with pytest.raises(SessionError, match="game is required"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="ch123",
                game="  \t  ",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_package_sha256_invalid_not_hex(self):
        """Non-hex package_sha256 should fail."""
        with pytest.raises(SessionError, match="SHA-256 hex digest"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="ch123",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
                package_sha256="not_hex_at_all!!",
            )

    def test_package_sha256_invalid_wrong_length(self):
        """package_sha256 with wrong length should fail."""
        with pytest.raises(SessionError, match="SHA-256 hex digest"):
            LiveSessionManifest(
                session_id="valid_id",
                channel_id="ch123",
                game="Arma",
                created_at=datetime.now(UTC).isoformat(),
                package_sha256="abc123",  # Too short
            )

    def test_package_sha256_valid_64_hex_chars(self):
        """Valid 64-char hex SHA-256 should succeed."""
        valid_hash = "a" * 64
        manifest = LiveSessionManifest(
            session_id="valid_id",
            channel_id="ch123",
            game="Arma",
            created_at=datetime.now(UTC).isoformat(),
            package_sha256=valid_hash,
        )
        assert manifest.package_sha256 == valid_hash

    def test_package_sha256_none_is_valid(self):
        """None (default) for package_sha256 should be valid."""
        manifest = LiveSessionManifest(
            session_id="valid_id",
            channel_id="ch123",
            game="Arma",
            created_at=datetime.now(UTC).isoformat(),
            package_sha256=None,
        )
        assert manifest.package_sha256 is None


class TestLiveSessionManifestSerialization:
    """Test to_dict() and from_dict() round-trip."""

    def test_to_dict_minimal(self):
        """Minimal manifest should serialize to dict correctly."""
        manifest = LiveSessionManifest(
            session_id="sess1",
            channel_id="ch123",
            game="Arma",
            created_at="2026-11-12T10:00:00+00:00",
        )
        data = manifest.to_dict()
        assert data["session_id"] == "sess1"
        assert data["channel_id"] == "ch123"
        assert data["game"] == "Arma"
        assert data["state"] == "PREPARED"
        assert data["package_sha256"] is None
        assert data["permanent_ledgers"] == []
        assert data["temporary_roots"] == []
        assert data["events"] == []

    def test_from_dict_minimal(self):
        """Deserializing minimal dict should restore manifest."""
        data = {
            "session_id": "sess1",
            "channel_id": "ch123",
            "game": "Arma",
            "created_at": "2026-11-12T10:00:00+00:00",
            "state": "PREPARED",
        }
        manifest = LiveSessionManifest.from_dict(data)
        assert manifest.session_id == "sess1"
        assert manifest.state == SessionState.PREPARED

    def test_round_trip_with_all_fields(self):
        """Round-trip serialization with all fields should preserve data."""
        original = LiveSessionManifest(
            session_id="sess1",
            channel_id="ch123",
            game="Arma",
            created_at="2026-11-12T10:00:00+00:00",
            state=SessionState.PUBLISHING,
            package_sha256="a" * 64,
            live_id="live_abc123",
            owner_order_hash="b" * 64,
            owner_success_ack="c" * 64,
            permanent_ledgers=("ledger1", "ledger2"),
            temporary_roots=("tmp1", "tmp2"),
            events=(
                {"at": "2026-11-12T10:00:00+00:00", "from": "PREPARED", "to": "READY_FOR_REVIEW"},
                {
                    "at": "2026-11-12T10:01:00+00:00",
                    "from": "READY_FOR_REVIEW",
                    "to": "LIVE_DETECTED",
                },
            ),
        )
        serialized = original.to_dict()
        restored = LiveSessionManifest.from_dict(serialized)

        assert restored.session_id == original.session_id
        assert restored.channel_id == original.channel_id
        assert restored.game == original.game
        assert restored.state == original.state
        assert restored.package_sha256 == original.package_sha256
        assert restored.live_id == original.live_id
        assert restored.owner_order_hash == original.owner_order_hash
        assert restored.owner_success_ack == original.owner_success_ack
        assert restored.permanent_ledgers == original.permanent_ledgers
        assert restored.temporary_roots == original.temporary_roots
        assert len(restored.events) == len(original.events)


class TestLiveSessionStoreCreate:
    """Test LiveSessionStore.create() method."""

    def test_create_new_session_succeeds(self, tmp_path):
        """Creating a new session should return manifest in PREPARED state."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        manifest = store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        assert manifest.session_id == "test_sess_1"
        assert manifest.channel_id == "ch_berto"
        assert manifest.game == "Arma Reforger"
        assert manifest.state == SessionState.PREPARED
        assert manifest.created_at is not None

    def test_create_persists_to_disk(self, tmp_path):
        """Created manifest should be persisted to <root>/<session_id>/manifest.json."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        expected_path = tmp_path / "live_sessions" / "test_sess_1" / "manifest.json"
        assert expected_path.exists()
        assert expected_path.is_file()

    def test_create_duplicate_session_raises_error(self, tmp_path):
        """Creating a session that already exists should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        with pytest.raises(SessionError, match="session already exists"):
            store.create(
                session_id="test_sess_1",
                channel_id="ch_berto",
                game="Arma Reforger",
            )

    def test_create_with_invalid_session_id_raises_error(self, tmp_path):
        """Creating with invalid session_id should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        with pytest.raises(SessionError, match="invalid session_id|safe path component"):
            store.create(
                session_id="invalid/id",
                channel_id="ch_berto",
                game="Arma",
            )


class TestLiveSessionStoreLoad:
    """Test LiveSessionStore.load() method."""

    def test_load_existing_session(self, tmp_path):
        """Loading an existing session should return the manifest."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        created = store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        loaded = store.load("test_sess_1")
        assert loaded.session_id == created.session_id
        assert loaded.state == created.state

    def test_load_nonexistent_session_raises_file_not_found(self, tmp_path):
        """Loading a non-existent session should raise FileNotFoundError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        with pytest.raises(FileNotFoundError):
            store.load("nonexistent_session")

    def test_load_after_manual_json_edit(self, tmp_path):
        """Loading should correctly deserialize manually edited JSON."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        manifest_path = tmp_path / "live_sessions" / "test_sess_1" / "manifest.json"

        # Read, modify, and rewrite JSON manually
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["state"] = "PUBLISHING"
        data["live_id"] = "manual_live_id"
        manifest_path.write_text(json.dumps(data), encoding="utf-8")

        # Load should reflect the changes
        loaded = store.load("test_sess_1")
        assert loaded.state == SessionState.PUBLISHING
        assert loaded.live_id == "manual_live_id"


class TestLiveSessionStoreTransition:
    """Test LiveSessionStore.transition() method."""

    def test_transition_from_prepared_to_ready_for_review(self, tmp_path):
        """Valid transition from PREPARED to READY_FOR_REVIEW should succeed."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        manifest = store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        assert manifest.state == SessionState.READY_FOR_REVIEW

    def test_transition_records_event(self, tmp_path):
        """Transition should record an event with from/to/at."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        manifest = store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        assert len(manifest.events) == 1
        event = manifest.events[0]
        assert event["from"] == "PREPARED"
        assert event["to"] == "READY_FOR_REVIEW"
        assert "at" in event

    def test_transition_multiple_times_preserves_events(self, tmp_path):
        """Multiple transitions should accumulate events."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        manifest = store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        assert len(manifest.events) == 2
        assert manifest.events[0]["to"] == "READY_FOR_REVIEW"
        assert manifest.events[1]["from"] == "READY_FOR_REVIEW"
        assert manifest.events[1]["to"] == "LIVE_DETECTED"

    def test_transition_invalid_raises_session_error(self, tmp_path):
        """Transition to disallowed state should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # PREPARED can only go to READY_FOR_REVIEW, not directly to APPLIED
        with pytest.raises(SessionError, match="invalid transition"):
            store.transition("test_sess_1", SessionState.APPLIED)

    def test_transition_with_updates_applies_extras(self, tmp_path):
        """Transition with **updates should apply extra fields."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        hash_value = "a" * 64
        manifest = store.transition(
            "test_sess_1",
            SessionState.READY_FOR_REVIEW,
            package_sha256=hash_value,
            live_id="live_123",
        )
        assert manifest.package_sha256 == hash_value
        assert manifest.live_id == "live_123"

    def test_transition_persists_to_disk(self, tmp_path):
        """Transitioned state should be persisted to disk."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)

        # Create a new store instance and load the session
        store2 = LiveSessionStore(root=tmp_path / "live_sessions")
        loaded = store2.load("test_sess_1")
        assert loaded.state == SessionState.READY_FOR_REVIEW

    def test_transition_chain_through_multiple_states(self, tmp_path):
        """Should be able to transition through a valid chain."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        manifest = store.transition("test_sess_1", SessionState.CLAIMED)
        assert manifest.state == SessionState.CLAIMED


class TestLiveSessionStoreTerminalState:
    """Test that CLEANED is a terminal state."""

    def test_cleaned_state_no_transitions_allowed(self, tmp_path):
        """No transition should be allowed from CLEANED state."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition through the entire valid chain to CLEANED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)
        store.transition("test_sess_1", SessionState.OWNER_CONFIRMED)
        store.transition("test_sess_1", SessionState.CONSOLIDATED)
        store.transition("test_sess_1", SessionState.CLEANED)

        # Now try to transition from CLEANED - should fail
        with pytest.raises(SessionError, match="invalid transition"):
            store.transition("test_sess_1", SessionState.CONSOLIDATED)


class TestLiveSessionStoreAcknowledgeSuccess:
    """Test LiveSessionStore.acknowledge_success() method."""

    def test_acknowledge_success_from_published_state(self, tmp_path):
        """acknowledge_success should work from PUBLISHED state."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition to PUBLISHED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)

        # Now acknowledge success
        manifest = store.acknowledge_success("test_sess_1", "success message")
        assert manifest.state == SessionState.OWNER_CONFIRMED

    def test_acknowledge_success_not_published_raises_error(self, tmp_path):
        """acknowledge_success from non-PUBLISHED state should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Session is in PREPARED state
        with pytest.raises(SessionError, match="PUBLISHED state"):
            store.acknowledge_success("test_sess_1", "message")

    def test_acknowledge_success_empty_message_raises_error(self, tmp_path):
        """acknowledge_success with empty message should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition to PUBLISHED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)

        # Empty string should fail
        with pytest.raises(SessionError, match="success message is required"):
            store.acknowledge_success("test_sess_1", "")

    def test_acknowledge_success_whitespace_message_raises_error(self, tmp_path):
        """acknowledge_success with whitespace-only message should raise SessionError."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition to PUBLISHED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)

        # Whitespace-only should fail
        with pytest.raises(SessionError, match="success message is required"):
            store.acknowledge_success("test_sess_1", "   \t\n   ")

    def test_acknowledge_success_stores_sha256_hash(self, tmp_path):
        """acknowledge_success should store owner_success_ack as SHA-256 of trimmed message."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition to PUBLISHED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)

        # Acknowledge with a message
        message = "success message"
        manifest = store.acknowledge_success("test_sess_1", message)

        # Calculate expected hash
        expected_hash = hashlib.sha256(message.strip().encode("utf-8")).hexdigest()

        assert manifest.owner_success_ack == expected_hash
        assert len(manifest.owner_success_ack) == 64
        assert all(c in "0123456789abcdef" for c in manifest.owner_success_ack)

    def test_acknowledge_success_with_whitespace_message_trims_before_hashing(self, tmp_path):
        """acknowledge_success should trim whitespace from message before hashing."""
        store = LiveSessionStore(root=tmp_path / "live_sessions")
        store.create(
            session_id="test_sess_1",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        # Transition to PUBLISHED
        store.transition("test_sess_1", SessionState.READY_FOR_REVIEW)
        store.transition("test_sess_1", SessionState.LIVE_DETECTED)
        store.transition("test_sess_1", SessionState.CLAIMED)
        store.transition("test_sess_1", SessionState.APPLIED)
        store.transition("test_sess_1", SessionState.VERIFIED)
        store.transition("test_sess_1", SessionState.CAPTURING)
        store.transition("test_sess_1", SessionState.PUBLISHING)
        store.transition("test_sess_1", SessionState.PUBLISHED)

        # Message with surrounding whitespace
        message_with_whitespace = "  success message  \n"
        manifest1 = store.acknowledge_success("test_sess_1", message_with_whitespace)

        # Get a fresh store and test the same message without whitespace
        store2 = LiveSessionStore(root=tmp_path / "live_sessions")
        # Transition a new session to PUBLISHED to test hash comparison
        store2.create(
            session_id="test_sess_2",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        store2.transition("test_sess_2", SessionState.READY_FOR_REVIEW)
        store2.transition("test_sess_2", SessionState.LIVE_DETECTED)
        store2.transition("test_sess_2", SessionState.CLAIMED)
        store2.transition("test_sess_2", SessionState.APPLIED)
        store2.transition("test_sess_2", SessionState.VERIFIED)
        store2.transition("test_sess_2", SessionState.CAPTURING)
        store2.transition("test_sess_2", SessionState.PUBLISHING)
        store2.transition("test_sess_2", SessionState.PUBLISHED)

        manifest2 = store2.acknowledge_success("test_sess_2", "success message")

        # Both should have the same hash since whitespace is trimmed
        assert manifest1.owner_success_ack == manifest2.owner_success_ack


class TestLiveSessionRoundTrip:
    """Test round-trip persistence and state consistency."""

    def test_round_trip_create_and_load(self, tmp_path):
        """Create session, close store, open new store, and load should retrieve same data."""
        session_root = tmp_path / "live_sessions"

        # Create session with first store
        store1 = LiveSessionStore(root=session_root)
        created = store1.create(
            session_id="round_trip_test",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        original_created_at = created.created_at

        # Load with second store instance
        store2 = LiveSessionStore(root=session_root)
        loaded = store2.load("round_trip_test")

        assert loaded.session_id == "round_trip_test"
        assert loaded.channel_id == "ch_berto"
        assert loaded.game == "Arma Reforger"
        assert loaded.state == SessionState.PREPARED
        assert loaded.created_at == original_created_at

    def test_round_trip_after_transition(self, tmp_path):
        """Transition, close store, reopen, and load should show updated state."""
        session_root = tmp_path / "live_sessions"

        # Create and transition with first store
        store1 = LiveSessionStore(root=session_root)
        store1.create(
            session_id="round_trip_transition",
            channel_id="ch_berto",
            game="Arma Reforger",
        )
        store1.transition(
            "round_trip_transition",
            SessionState.READY_FOR_REVIEW,
            package_sha256="a" * 64,
        )

        # Load with second store instance
        store2 = LiveSessionStore(root=session_root)
        loaded = store2.load("round_trip_transition")

        assert loaded.state == SessionState.READY_FOR_REVIEW
        assert loaded.package_sha256 == "a" * 64
        assert len(loaded.events) == 1

    def test_round_trip_through_full_chain(self, tmp_path):
        """Transition through full state chain and verify persistence."""
        session_root = tmp_path / "live_sessions"

        store = LiveSessionStore(root=session_root)
        store.create(
            session_id="full_chain",
            channel_id="ch_berto",
            game="Arma Reforger",
        )

        # Go through full valid chain
        states_to_transition = [
            SessionState.READY_FOR_REVIEW,
            SessionState.LIVE_DETECTED,
            SessionState.CLAIMED,
            SessionState.APPLIED,
            SessionState.VERIFIED,
            SessionState.CAPTURING,
            SessionState.PUBLISHING,
            SessionState.PUBLISHED,
            SessionState.OWNER_CONFIRMED,
            SessionState.CONSOLIDATED,
            SessionState.CLEANED,
        ]

        for state in states_to_transition:
            store.transition("full_chain", state)

        # Reload and verify final state
        store2 = LiveSessionStore(root=session_root)
        final = store2.load("full_chain")
        assert final.state == SessionState.CLEANED
        assert len(final.events) == len(states_to_transition)
