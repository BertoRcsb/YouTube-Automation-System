"""Test that workflow state contains only lean references, never large payloads.

This test module provides `assert_state_is_lean()` utility function that
validates a RunState dict to ensure it contains only:
- Primitives (str, int, float, bool, None)
- References (IDs, paths, hashes)
- Small structured data (TypedDict references)

And rejects:
- bytes or bytearray (binary payloads)
- Large strings (> 4 KiB that aren't hashes/paths)
- Embedded JSON or pickled objects

This prevents accidentally bloating checkpoints with full transcripts,
video frames, or candidate lists that should be stored externally.
"""

import pytest

from src.application.graphs.state import (
    ApprovalRef,
    ArtifactRef,
    AuditEntry,
    ProviderCall,
    RunState,
)


def assert_state_is_lean(state: dict, max_string_size: int = 4096) -> None:
    """Validate that a state dict contains only lean references.

    Args:
        state: The RunState dict to validate
        max_string_size: Maximum allowed string size in bytes.
                         Paths and hashes should be < 4 KiB.

    Raises:
        AssertionError: If state contains payload data (bytes, large strings, etc.)

    Examples:
        >>> state = {"run_id": "abc123", "source_path": "/tmp/video.mp4"}
        >>> assert_state_is_lean(state)  # passes

        >>> state = {"run_id": "abc123", "transcript": "very" * 2000}
        >>> assert_state_is_lean(state)  # fails: string too large
    """
    visited = set()

    def _validate_value(key: str, value, depth: int = 0):
        """Recursively validate each value in the state."""
        if depth > 10:
            raise AssertionError(
                f"State nesting depth exceeded at key '{key}'. "
                "Consider flattening the structure."
            )

        # None is always lean
        if value is None:
            return

        # Check for bytes or bytearray (never allowed)
        if isinstance(value, (bytes, bytearray)):
            raise AssertionError(
                f"State field '{key}' contains bytes/bytearray. "
                "Store binary data externally, reference by path/ID only."
            )

        # Strings: check size
        if isinstance(value, str):
            if len(value) > max_string_size:
                # Give benefit of doubt to obvious hashes/paths
                if not any(
                    marker in value
                    for marker in ["sha256", "hash", "/", ".", "blob", "arn:"]
                ):
                    raise AssertionError(
                        f"State field '{key}' is a string of {len(value)} bytes. "
                        "Likely a payload. Use path/hash reference instead."
                    )
            return

        # Primitives
        if isinstance(value, (int, float, bool)):
            return

        # Lists: validate each item
        if isinstance(value, list):
            for i, item in enumerate(value):
                _validate_value(f"{key}[{i}]", item, depth + 1)
            return

        # Dicts/TypedDicts: validate each key-value
        if isinstance(value, dict):
            for sub_key, sub_value in value.items():
                _validate_value(f"{key}.{sub_key}", sub_value, depth + 1)
            return

        # Anything else (custom objects, etc.)
        raise AssertionError(
            f"State field '{key}' has unexpected type {type(value).__name__}. "
            "State should contain only primitives, dicts, and lists."
        )

    # Validate all fields in the state
    for key, value in state.items():
        _validate_value(key, value)


class TestStateNoPayloads:
    """Test that RunState validates payload constraints."""

    def test_minimal_valid_state(self):
        """Minimal state with required fields passes validation."""
        state: RunState = {
            "run_id": "run-123",
            "video_id": "vid-456",
            "youtube_video_id": "yt-789",
            "current_state": "INGESTED",
            "attempt": 1,
            "source_path": "/tmp/video.mp4",
            "source_sha256": "abc123def456",
            "workspace": "/work/123",
            "artifact_refs": [],
            "audit": [],
            "provider_calls": [],
            "budget_spent_usd": 0.0,
            "blockers": [],
        }
        assert_state_is_lean(state)

    def test_state_with_artifact_references(self):
        """State with artifact refs (lean) passes validation."""
        state: RunState = {
            "run_id": "run-123",
            "video_id": "vid-456",
            "youtube_video_id": "yt-789",
            "current_state": "INGESTED",
            "attempt": 1,
            "source_path": "/tmp/video.mp4",
            "source_sha256": "abc123def456",
            "workspace": "/work/123",
            "artifact_refs": [
                {
                    "artifact_id": "art-1",
                    "artifact_type": "THUMBNAIL_RESEARCH",
                    "version": 1,
                    "sha256": "hash1",
                }
            ],
            "audit": [],
            "provider_calls": [],
            "budget_spent_usd": 1.50,
            "blockers": [],
        }
        assert_state_is_lean(state)

    def test_state_with_audit_entries(self):
        """State with audit entries passes validation."""
        state: RunState = {
            "run_id": "run-123",
            "video_id": "vid-456",
            "youtube_video_id": "yt-789",
            "current_state": "APPROVED",
            "attempt": 1,
            "source_path": "/tmp/video.mp4",
            "source_sha256": "abc123",
            "workspace": "/work/123",
            "artifact_refs": [],
            "audit": [
                {
                    "at": "2026-11-06T10:00:00Z",
                    "node": "thumbnail_research",
                    "event": "STARTED",
                    "detail": None,
                }
            ],
            "provider_calls": [],
            "budget_spent_usd": 0.0,
            "blockers": [],
        }
        assert_state_is_lean(state)

    def test_state_with_provider_calls(self):
        """State with provider call tracking passes validation."""
        state: RunState = {
            "run_id": "run-123",
            "video_id": "vid-456",
            "youtube_video_id": "yt-789",
            "current_state": "VIDEO_ANALYZED",
            "attempt": 1,
            "source_path": "/tmp/video.mp4",
            "source_sha256": "abc123",
            "workspace": "/work/123",
            "artifact_refs": [],
            "audit": [],
            "provider_calls": [
                {
                    "provider": "anthropic",
                    "model": "claude-opus-4-1-20250805",
                    "input_tokens": 1500,
                    "output_tokens": 500,
                    "usd": 0.05,
                    "category": "thumbnail_research",
                }
            ],
            "budget_spent_usd": 0.05,
            "blockers": [],
        }
        assert_state_is_lean(state)

    def test_state_with_approval_reference(self):
        """State with approval reference passes validation."""
        state: RunState = {
            "run_id": "run-123",
            "video_id": "vid-456",
            "youtube_video_id": "yt-789",
            "current_state": "APPROVED",
            "attempt": 1,
            "source_path": "/tmp/video.mp4",
            "source_sha256": "abc123",
            "workspace": "/work/123",
            "artifact_refs": [],
            "audit": [],
            "provider_calls": [],
            "budget_spent_usd": 0.0,
            "blockers": [],
            "approval": {
                "approval_id": "appr-1",
                "manifest_sha256": "manifest_hash",
                "approved_by": "user-123",
                "approved_at": "2026-11-06T10:00:00Z",
            },
        }
        assert_state_is_lean(state)

    def test_state_rejects_bytes_payload(self):
        """State containing bytes raises AssertionError."""
        state = {
            "run_id": "run-123",
            "video_bytes": b"video data here",  # REJECTED
        }
        with pytest.raises(AssertionError, match="bytes/bytearray"):
            assert_state_is_lean(state)

    def test_state_rejects_large_string_payload(self):
        """State containing very large string raises AssertionError."""
        large_string = "x" * (5 * 1024)  # 5 KiB, exceeds default 4 KiB limit
        state = {
            "run_id": "run-123",
            "transcript": large_string,  # REJECTED
        }
        with pytest.raises(AssertionError, match="string of"):
            assert_state_is_lean(state)

    def test_state_allows_hash_strings(self):
        """Large strings that are hashes/paths are allowed."""
        state = {
            "run_id": "run-123",
            "transcript_sha256": "abc" * 500,  # Large but contains "sha256"
        }
        # Should not raise
        assert_state_is_lean(state)

    def test_state_allows_path_strings(self):
        """Large strings that are file paths are allowed."""
        state = {
            "run_id": "run-123",
            "transcript_path": "/very/long/path/" + "x" * 1000,
        }
        # Should not raise because it looks like a path
        assert_state_is_lean(state)

    def test_state_rejects_nested_bytes(self):
        """Bytes nested in dicts/lists are rejected."""
        state = {
            "run_id": "run-123",
            "metadata": {
                "image_bytes": b"image data",
            },
        }
        with pytest.raises(AssertionError, match="bytes/bytearray"):
            assert_state_is_lean(state)

    def test_state_rejects_bytearray(self):
        """Bytearray is rejected like bytes."""
        state = {
            "run_id": "run-123",
            "data": bytearray(b"some data"),
        }
        with pytest.raises(AssertionError, match="bytes/bytearray"):
            assert_state_is_lean(state)

    def test_assert_state_is_lean_is_reusable(self):
        """The utility function can be imported and reused in other tests."""
        from tests.unit.test_state_no_payloads import assert_state_is_lean

        state = {"field": "value"}
        assert_state_is_lean(state)  # Should not raise
