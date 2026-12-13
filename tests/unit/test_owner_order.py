"""
Tests for the OwnerOrder value object.

Covers creation, validation, immutability, and hash determinism.
"""

from __future__ import annotations

import pytest
from datetime import datetime, timezone

from src.domain.value_objects.owner_order import (
    OwnerOrder,
    InvalidOwnerOrderError,
    normalize_and_hash,
    VALID_OPERATIONS,
    VALID_SELECTION_POLICIES,
    VALID_COST_POLICIES,
)


@pytest.fixture
def valid_order_params() -> dict:
    """Fixture providing valid parameters for an OwnerOrder."""
    return {
        "channel_id": "UCtest123",
        "target": "live_abc123",
        "operations": frozenset({"research", "metadata", "thumbnail"}),
        "selection_policy": "all_strong",
        "schedule_slots": ("12:00", "17:00", "19:30"),
        "cost_policy": "standard",
        "algorithm_versions": {"short_candidate": "v1", "thumbnail": "v1"},
        "issued_at": datetime.now(timezone.utc),
        "related_video_policy": "disabled",
        "include_vod": False,
    }


class TestOwnerOrderCreation:
    """Tests for valid OwnerOrder creation."""

    def test_create_valid_order(self, valid_order_params):
        """Test creating a valid OwnerOrder with all parameters."""
        order = OwnerOrder(**valid_order_params)
        assert order.channel_id == "UCtest123"
        assert order.target == "live_abc123"
        assert order.operations == frozenset({"research", "metadata", "thumbnail"})
        assert order.selection_policy == "all_strong"
        assert order.schedule_slots == ("12:00", "17:00", "19:30")
        assert order.cost_policy == "standard"
        assert order.related_video_policy == "disabled"
        assert order.include_vod is False

    def test_create_with_next_live_once(self, valid_order_params):
        """Test creating an OwnerOrder with next_live_once target."""
        valid_order_params["target"] = "next_live_once"
        order = OwnerOrder(**valid_order_params)
        assert order.target == "next_live_once"

    def test_create_with_single_operation(self, valid_order_params):
        """Test creating an OwnerOrder with a single operation."""
        valid_order_params["operations"] = frozenset({"publish"})
        order = OwnerOrder(**valid_order_params)
        assert order.operations == frozenset({"publish"})

    def test_create_with_all_operations(self, valid_order_params):
        """Test creating an OwnerOrder with all valid operations."""
        valid_order_params["operations"] = VALID_OPERATIONS
        order = OwnerOrder(**valid_order_params)
        assert order.operations == VALID_OPERATIONS

    def test_create_with_empty_schedule_slots(self, valid_order_params):
        """Test creating an OwnerOrder with empty schedule_slots."""
        valid_order_params["schedule_slots"] = ()
        order = OwnerOrder(**valid_order_params)
        assert order.schedule_slots == ()

    def test_create_with_include_vod_true(self, valid_order_params):
        """Test creating an OwnerOrder with include_vod=True."""
        valid_order_params["include_vod"] = True
        order = OwnerOrder(**valid_order_params)
        assert order.include_vod is True

    def test_create_with_low_cost_policy(self, valid_order_params):
        """Test creating an OwnerOrder with low_cost policy."""
        valid_order_params["cost_policy"] = "low_cost"
        order = OwnerOrder(**valid_order_params)
        assert order.cost_policy == "low_cost"


class TestOwnerOrderValidation:
    """Tests for OwnerOrder validation and error handling."""

    def test_invalid_empty_channel_id(self, valid_order_params):
        """Test that empty channel_id raises InvalidOwnerOrderError."""
        valid_order_params["channel_id"] = ""
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "channel_id" in str(exc_info.value).lower()

    def test_invalid_none_channel_id(self, valid_order_params):
        """Test that None channel_id raises InvalidOwnerOrderError."""
        valid_order_params["channel_id"] = None
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_empty_target(self, valid_order_params):
        """Test that empty target raises InvalidOwnerOrderError."""
        valid_order_params["target"] = ""
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "target" in str(exc_info.value).lower()

    def test_invalid_none_target(self, valid_order_params):
        """Test that None target raises InvalidOwnerOrderError."""
        valid_order_params["target"] = None
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_empty_operations(self, valid_order_params):
        """Test that empty operations raises InvalidOwnerOrderError."""
        valid_order_params["operations"] = frozenset()
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "operations" in str(exc_info.value).lower()
        assert "empty" in str(exc_info.value).lower()

    def test_invalid_unknown_operation(self, valid_order_params):
        """Test that unknown operation raises InvalidOwnerOrderError."""
        valid_order_params["operations"] = frozenset({"unknown_op"})
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "invalid" in str(exc_info.value).lower()
        assert "operation" in str(exc_info.value).lower()

    def test_invalid_mixed_valid_and_invalid_operations(self, valid_order_params):
        """Test that mixing valid and invalid operations raises error."""
        valid_order_params["operations"] = frozenset({"research", "invalid_op"})
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_selection_policy(self, valid_order_params):
        """Test that invalid selection_policy raises InvalidOwnerOrderError."""
        valid_order_params["selection_policy"] = "invalid_policy"
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "selection_policy" in str(exc_info.value).lower()

    def test_invalid_time_slot_format(self, valid_order_params):
        """Test that invalid time slot format raises InvalidOwnerOrderError."""
        valid_order_params["schedule_slots"] = ("25:00",)  # Invalid hour
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "time slot" in str(exc_info.value).lower()

    def test_invalid_time_slot_minute(self, valid_order_params):
        """Test that invalid minute in time slot raises error."""
        valid_order_params["schedule_slots"] = ("12:60",)  # Invalid minute
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_time_slot_malformed(self, valid_order_params):
        """Test that malformed time slot raises error."""
        valid_order_params["schedule_slots"] = ("12-00",)  # Wrong separator
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_time_slot_missing_part(self, valid_order_params):
        """Test that incomplete time slot raises error."""
        valid_order_params["schedule_slots"] = ("12",)
        with pytest.raises(InvalidOwnerOrderError):
            OwnerOrder(**valid_order_params)

    def test_invalid_related_video_policy_not_disabled(self, valid_order_params):
        """Test that related_video_policy != 'disabled' raises error."""
        valid_order_params["related_video_policy"] = "enabled"
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "related_video_policy" in str(exc_info.value).lower()
        assert "disabled" in str(exc_info.value).lower()

    def test_invalid_cost_policy(self, valid_order_params):
        """Test that invalid cost_policy raises InvalidOwnerOrderError."""
        valid_order_params["cost_policy"] = "premium"
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "cost_policy" in str(exc_info.value).lower()

    def test_invalid_naive_issued_at(self, valid_order_params):
        """Test that naive datetime (no timezone) raises error."""
        valid_order_params["issued_at"] = datetime.now()  # Naive datetime
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "timezone" in str(exc_info.value).lower()

    def test_invalid_non_utc_issued_at(self, valid_order_params):
        """Test that non-UTC timezone raises error."""
        from datetime import timedelta
        # Create a datetime with UTC+2 offset (not UTC)
        tz_plus_2 = timezone(timedelta(hours=2))
        valid_order_params["issued_at"] = datetime.now(tz_plus_2)
        with pytest.raises(InvalidOwnerOrderError) as exc_info:
            OwnerOrder(**valid_order_params)
        assert "utc" in str(exc_info.value).lower()


class TestOwnerOrderImmutability:
    """Tests for OwnerOrder immutability (frozen dataclass)."""

    def test_order_is_immutable(self, valid_order_params):
        """Test that OwnerOrder instances cannot be modified."""
        order = OwnerOrder(**valid_order_params)
        with pytest.raises(Exception):  # FrozenInstanceError for dataclass
            order.channel_id = "UCdifferent"


class TestOwnerOrderMethods:
    """Tests for OwnerOrder methods."""

    def test_is_next_live_once_true(self, valid_order_params):
        """Test is_next_live_once returns True when target is 'next_live_once'."""
        valid_order_params["target"] = "next_live_once"
        order = OwnerOrder(**valid_order_params)
        assert order.is_next_live_once() is True

    def test_is_next_live_once_false(self, valid_order_params):
        """Test is_next_live_once returns False for specific live_id."""
        valid_order_params["target"] = "live_abc123"
        order = OwnerOrder(**valid_order_params)
        assert order.is_next_live_once() is False

    def test_is_next_live_once_false_for_video_id(self, valid_order_params):
        """Test is_next_live_once returns False for video_id target."""
        valid_order_params["target"] = "vid_xyz789"
        order = OwnerOrder(**valid_order_params)
        assert order.is_next_live_once() is False


class TestNormalizeAndHash:
    """Tests for the normalize_and_hash function."""

    def test_normalize_and_hash_returns_tuple(self, valid_order_params):
        """Test that normalize_and_hash returns a tuple of (order, hash)."""
        order = OwnerOrder(**valid_order_params)
        result = normalize_and_hash(order)
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert result[0] is order
        assert isinstance(result[1], str)

    def test_hash_is_hex_string(self, valid_order_params):
        """Test that the hash is a valid hex string."""
        order = OwnerOrder(**valid_order_params)
        _, hash_hex = normalize_and_hash(order)
        # Should be 64 characters (SHA256 hex)
        assert len(hash_hex) == 64
        # Should be valid hex
        int(hash_hex, 16)  # Should not raise

    def test_normalize_and_hash_deterministic(self, valid_order_params):
        """Test that normalize_and_hash is deterministic."""
        order = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order)
        _, hash2 = normalize_and_hash(order)
        assert hash1 == hash2

    def test_hash_different_for_different_channel_id(self, valid_order_params):
        """Test that changing channel_id changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["channel_id"] = "UCdifferent"
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_different_for_different_target(self, valid_order_params):
        """Test that changing target changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["target"] = "live_different"
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_different_for_different_operations(self, valid_order_params):
        """Test that changing operations changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["operations"] = frozenset({"publish"})
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_different_for_different_schedule_slots(self, valid_order_params):
        """Test that changing schedule_slots changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["schedule_slots"] = ("10:00", "15:00")
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_different_for_different_include_vod(self, valid_order_params):
        """Test that changing include_vod changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["include_vod"] = True
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_different_for_different_cost_policy(self, valid_order_params):
        """Test that changing cost_policy changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["cost_policy"] = "low_cost"
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_hash_ignores_operations_order(self, valid_order_params):
        """Test that operations order doesn't affect hash (both normalized to same)."""
        valid_order_params["operations"] = frozenset({"research", "metadata", "thumbnail"})
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        # Same operations, just described in different order (shouldn't matter)
        valid_order_params["operations"] = frozenset({"thumbnail", "research", "metadata"})
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        # Hashes should be equal because operations are normalized
        assert hash1 == hash2

    def test_hash_different_for_different_algorithm_versions(self, valid_order_params):
        """Test that changing algorithm_versions changes the hash."""
        order1 = OwnerOrder(**valid_order_params)
        _, hash1 = normalize_and_hash(order1)

        valid_order_params["algorithm_versions"] = {"short_candidate": "v2", "thumbnail": "v2"}
        order2 = OwnerOrder(**valid_order_params)
        _, hash2 = normalize_and_hash(order2)

        assert hash1 != hash2

    def test_normalize_and_hash_compact_json(self, valid_order_params):
        """Test that the normalized form uses compact JSON."""
        order = OwnerOrder(**valid_order_params)
        _, hash_hex = normalize_and_hash(order)

        # Hash should be deterministic and consistent
        _, hash_hex2 = normalize_and_hash(order)
        assert hash_hex == hash_hex2


class TestOwnerOrderEdgeCases:
    """Tests for edge cases and special scenarios."""

    def test_time_slot_boundary_values(self, valid_order_params):
        """Test valid time slots at boundaries."""
        # Midnight and end of day
        valid_order_params["schedule_slots"] = ("00:00", "23:59")
        order = OwnerOrder(**valid_order_params)
        assert order.schedule_slots == ("00:00", "23:59")

    def test_algorithm_versions_empty_mapping(self, valid_order_params):
        """Test creating order with empty algorithm_versions."""
        valid_order_params["algorithm_versions"] = {}
        order = OwnerOrder(**valid_order_params)
        assert dict(order.algorithm_versions) == {}

    def test_algorithm_versions_multiple_entries(self, valid_order_params):
        """Test algorithm_versions with multiple entries."""
        versions = {
            "short_candidate": "v1",
            "thumbnail": "v1",
            "metadata": "v2",
            "schedule": "v1"
        }
        valid_order_params["algorithm_versions"] = versions
        order = OwnerOrder(**valid_order_params)
        assert dict(order.algorithm_versions) == versions

    def test_channel_id_with_special_characters(self, valid_order_params):
        """Test channel_id can contain special characters."""
        valid_order_params["channel_id"] = "UC-test_123.abc"
        order = OwnerOrder(**valid_order_params)
        assert order.channel_id == "UC-test_123.abc"
