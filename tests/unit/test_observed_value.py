from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from src.domain.value_objects.observed_value import (
    InvalidObservedValueError,
    ObservedValue,
    unavailable,
)


class TestObservedValueValidCreation:
    """Test valid creation of ObservedValue instances for each status."""

    def test_create_measured_with_value(self):
        """Create a MEASURED ObservedValue with a concrete value."""
        value = ObservedValue(
            status="MEASURED",
            value=42,
            unit="views",
            source="youtube_analytics",
            market="BR",
        )
        assert value.status == "MEASURED"
        assert value.value == 42
        assert value.unit == "views"
        assert value.source == "youtube_analytics"
        assert value.market == "BR"

    def test_create_derived_with_value(self):
        """Create a DERIVED ObservedValue with a calculated value."""
        value = ObservedValue(
            status="DERIVED",
            value=0.75,
            unit="ratio",
            source="internal_calculation",
        )
        assert value.status == "DERIVED"
        assert value.value == 0.75

    def test_create_observed_correlation_with_value(self):
        """Create an OBSERVED_CORRELATION ObservedValue."""
        value = ObservedValue(
            status="OBSERVED_CORRELATION",
            value="positive",
            source="cohort_analysis",
            game="arma_reforger",
            mode="pvp",
        )
        assert value.status == "OBSERVED_CORRELATION"
        assert value.value == "positive"
        assert value.game == "arma_reforger"
        assert value.mode == "pvp"

    def test_create_hypothesis_with_value(self):
        """Create a HYPOTHESIS ObservedValue."""
        value = ObservedValue(
            status="HYPOTHESIS",
            value="high_retention_likely",
            limitations=("small_sample", "early_data"),
        )
        assert value.status == "HYPOTHESIS"
        assert value.value == "high_retention_likely"
        assert value.limitations == ("small_sample", "early_data")

    def test_create_unavailable_with_none_value(self):
        """Create an UNAVAILABLE ObservedValue with None value."""
        value = ObservedValue(
            status="UNAVAILABLE",
            value=None,
            market="global",
            format="short",
        )
        assert value.status == "UNAVAILABLE"
        assert value.value is None
        assert value.market == "global"
        assert value.format == "short"

    def test_create_with_timezone_aware_datetime(self):
        """Create ObservedValue with timezone-aware observed_at."""
        dt = datetime(2026, 11, 10, 15, 30, 0, tzinfo=UTC)
        value = ObservedValue(
            status="MEASURED",
            value=100,
            observed_at=dt,
        )
        assert value.observed_at == dt
        assert value.observed_at.tzinfo is not None

    def test_create_with_all_provenance_fields(self):
        """Create ObservedValue with comprehensive provenance."""
        value = ObservedValue(
            status="MEASURED",
            value=15000,
            unit="views",
            source="youtube_analytics",
            observed_at=datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC),
            market="BR",
            language="pt-BR",
            game="arma_reforger",
            mode="pvp",
            format="short",
            window="24h",
            sample_size=42,
            evidence_ids=("event_123", "event_124"),
            limitations=("sample_size_small",),
        )
        assert value.value == 15000
        assert value.unit == "views"
        assert value.source == "youtube_analytics"
        assert value.market == "BR"
        assert value.language == "pt-BR"
        assert value.game == "arma_reforger"
        assert value.mode == "pvp"
        assert value.format == "short"
        assert value.window == "24h"
        assert value.sample_size == 42
        assert value.evidence_ids == ("event_123", "event_124")
        assert value.limitations == ("sample_size_small",)

    def test_create_with_zero_sample_size(self):
        """Verify that sample_size=0 is valid (edge case for validation)."""
        value = ObservedValue(
            status="MEASURED",
            value=0,
            sample_size=0,
        )
        assert value.sample_size == 0

    def test_default_fields_are_none_or_empty(self):
        """Verify default values for optional fields."""
        value = ObservedValue(status="MEASURED", value=42)
        assert value.unit is None
        assert value.source is None
        assert value.observed_at is None
        assert value.market is None
        assert value.language is None
        assert value.game is None
        assert value.mode is None
        assert value.format is None
        assert value.window is None
        assert value.sample_size is None
        assert value.evidence_ids == ()
        assert value.limitations == ()


class TestObservedValueInvalidCreation:
    """Test rejection of invalid ObservedValue instances."""

    def test_reject_unavailable_with_nonnull_value(self):
        """Reject UNAVAILABLE status with a non-None value."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="UNAVAILABLE", value=42)
        assert "value must be None when status is UNAVAILABLE" in str(exc_info.value)

    def test_reject_unavailable_with_empty_string_value(self):
        """Reject UNAVAILABLE status with an empty string (still not None)."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="UNAVAILABLE", value="")
        assert "value must be None when status is UNAVAILABLE" in str(exc_info.value)

    def test_reject_measured_with_none_value(self):
        """Reject MEASURED status with None value."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="MEASURED", value=None)
        assert "value must not be None when status is 'MEASURED'" in str(exc_info.value)

    def test_reject_derived_with_none_value(self):
        """Reject DERIVED status with None value."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="DERIVED", value=None)
        assert "value must not be None when status is 'DERIVED'" in str(exc_info.value)

    def test_reject_observed_correlation_with_none_value(self):
        """Reject OBSERVED_CORRELATION status with None value."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="OBSERVED_CORRELATION", value=None)
        assert "value must not be None when status is 'OBSERVED_CORRELATION'" in str(exc_info.value)

    def test_reject_hypothesis_with_none_value(self):
        """Reject HYPOTHESIS status with None value."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="HYPOTHESIS", value=None)
        assert "value must not be None when status is 'HYPOTHESIS'" in str(exc_info.value)

    def test_reject_invalid_status(self):
        """Reject invalid status string."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="INVALID_STATUS", value=42)
        assert "status must be one of" in str(exc_info.value)

    def test_reject_naive_datetime(self):
        """Reject observed_at without timezone info."""
        naive_dt = datetime(2026, 11, 10, 12, 0, 0)
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="MEASURED", value=42, observed_at=naive_dt)
        assert "observed_at must be timezone-aware" in str(exc_info.value)

    def test_reject_negative_sample_size(self):
        """Reject negative sample_size."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="MEASURED", value=42, sample_size=-1)
        assert "sample_size must be >= 0" in str(exc_info.value)

    def test_reject_non_integer_sample_size(self):
        """Reject non-integer sample_size."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="MEASURED", value=42, sample_size=3.14)
        assert "sample_size must be an integer" in str(exc_info.value)

    def test_reject_non_datetime_observed_at(self):
        """Reject observed_at that is not a datetime object."""
        with pytest.raises(InvalidObservedValueError) as exc_info:
            ObservedValue(status="MEASURED", value=42, observed_at="2026-11-10")
        assert "observed_at must be a datetime object" in str(exc_info.value)


class TestUnavailableConvenienceFunction:
    """Test the unavailable() convenience function."""

    def test_unavailable_creates_correct_status_and_value(self):
        """Verify unavailable() creates status=UNAVAILABLE and value=None."""
        value = unavailable()
        assert value.status == "UNAVAILABLE"
        assert value.value is None

    def test_unavailable_preserves_provenance_market(self):
        """Verify unavailable() preserves market provenance."""
        value = unavailable(market="BR", game="arma_reforger")
        assert value.market == "BR"
        assert value.game == "arma_reforger"
        assert value.status == "UNAVAILABLE"
        assert value.value is None

    def test_unavailable_preserves_all_provenance_fields(self):
        """Verify unavailable() preserves comprehensive provenance."""
        dt = datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC)
        value = unavailable(
            unit="views",
            source="vidiq",
            observed_at=dt,
            market="global",
            language="en",
            game="tactical_shooter",
            mode="pve",
            format="long",
            window="7d",
            sample_size=100,
            evidence_ids=("ref_001", "ref_002"),
            limitations=("data_restricted", "partial_access"),
        )
        assert value.unit == "views"
        assert value.source == "vidiq"
        assert value.observed_at == dt
        assert value.market == "global"
        assert value.language == "en"
        assert value.game == "tactical_shooter"
        assert value.mode == "pve"
        assert value.format == "long"
        assert value.window == "7d"
        assert value.sample_size == 100
        assert value.evidence_ids == ("ref_001", "ref_002")
        assert value.limitations == ("data_restricted", "partial_access")

    def test_unavailable_with_none_evidence_ids(self):
        """Verify unavailable() converts None evidence_ids to empty tuple."""
        value = unavailable(evidence_ids=None)
        assert value.evidence_ids == ()

    def test_unavailable_with_none_limitations(self):
        """Verify unavailable() converts None limitations to empty tuple."""
        value = unavailable(limitations=None)
        assert value.limitations == ()

    def test_unavailable_with_explicit_empty_tuples(self):
        """Verify unavailable() accepts explicit empty tuples."""
        value = unavailable(evidence_ids=(), limitations=())
        assert value.evidence_ids == ()
        assert value.limitations == ()


class TestObservedValueFrozenness:
    """Test that ObservedValue instances are immutable."""

    def test_cannot_mutate_status(self):
        """Verify status field cannot be mutated."""
        value = ObservedValue(status="MEASURED", value=42)
        with pytest.raises(FrozenInstanceError):  # dataclass frozen raises AttributeError
            value.status = "DERIVED"

    def test_cannot_mutate_value(self):
        """Verify value field cannot be mutated."""
        value = ObservedValue(status="MEASURED", value=42)
        with pytest.raises(FrozenInstanceError):
            value.value = 100

    def test_cannot_mutate_evidence_ids(self):
        """Verify evidence_ids tuple is immutable."""
        value = ObservedValue(
            status="MEASURED",
            value=42,
            evidence_ids=("id1", "id2"),
        )
        # Tuples themselves are immutable
        with pytest.raises(TypeError):
            value.evidence_ids[0] = "new_id"


class TestObservedValueEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_create_with_string_value(self):
        """ObservedValue can hold string values."""
        value = ObservedValue(status="MEASURED", value="high_engagement")
        assert value.value == "high_engagement"

    def test_create_with_float_value(self):
        """ObservedValue can hold float values."""
        value = ObservedValue(status="MEASURED", value=3.14159)
        assert value.value == 3.14159

    def test_create_with_boolean_value(self):
        """ObservedValue can hold boolean values."""
        value = ObservedValue(status="MEASURED", value=True)
        assert value.value is True

    def test_create_with_complex_object(self):
        """ObservedValue can hold complex objects (dict, list, etc)."""
        data = {"key": "value", "nested": {"inner": 42}}
        value = ObservedValue(status="MEASURED", value=data)
        assert value.value == data

    def test_zero_is_valid_value(self):
        """Zero is a valid value (not confused with None)."""
        value = ObservedValue(status="MEASURED", value=0)
        assert value.value == 0
        assert value.value is not None

    def test_empty_string_is_valid_value(self):
        """Empty string is a valid value (not confused with None)."""
        value = ObservedValue(status="MEASURED", value="")
        assert value.value == ""
        assert value.value is not None

    def test_empty_list_is_valid_value(self):
        """Empty list is a valid value (not confused with None)."""
        value = ObservedValue(status="MEASURED", value=[])
        assert value.value == []
        assert value.value is not None

    def test_false_is_valid_value(self):
        """False is a valid value (not confused with None)."""
        value = ObservedValue(status="MEASURED", value=False)
        assert value.value is False
        assert value.value is not None
