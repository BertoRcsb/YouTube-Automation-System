"""Tests for schedule_learner module."""

import pytest
from src.application.services.learning.schedule_learner import (
    SlotPerformanceSample,
    InvalidSlotSampleError,
    learn_schedule_slots,
    DEFAULT_SCHEDULE_SLOTS,
    MIN_SAMPLES_PER_SLOT_TO_LEARN,
)


class TestSlotPerformanceSample:
    """Tests for SlotPerformanceSample dataclass validation."""

    def test_valid_slot_creation(self):
        """Test creating a valid sample with correct HH:MM format."""
        sample = SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=100.5)
        assert sample.slot == "12:00"
        assert sample.sample_count == 10
        assert sample.average_metric == 100.5

    def test_invalid_slot_format_too_short(self):
        """Test that invalid slot format raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="Invalid slot format"):
            SlotPerformanceSample(slot="12", sample_count=10, average_metric=100.0)

    def test_invalid_slot_format_no_colon(self):
        """Test that slot without colon raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="Invalid slot format"):
            SlotPerformanceSample(slot="1200", sample_count=10, average_metric=100.0)

    def test_invalid_slot_format_invalid_hour(self):
        """Test that slot with invalid hour raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="Invalid slot format"):
            SlotPerformanceSample(slot="25:00", sample_count=10, average_metric=100.0)

    def test_invalid_slot_format_invalid_minute(self):
        """Test that slot with invalid minute raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="Invalid slot format"):
            SlotPerformanceSample(slot="12:60", sample_count=10, average_metric=100.0)

    def test_invalid_slot_format_single_digit(self):
        """Test that slot with single digit hour/minute raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="Invalid slot format"):
            SlotPerformanceSample(slot="1:0", sample_count=10, average_metric=100.0)

    def test_negative_sample_count(self):
        """Test that negative sample_count raises InvalidSlotSampleError."""
        with pytest.raises(InvalidSlotSampleError, match="sample_count must be >= 0"):
            SlotPerformanceSample(slot="12:00", sample_count=-1, average_metric=100.0)

    def test_zero_sample_count_valid(self):
        """Test that zero sample_count is valid."""
        sample = SlotPerformanceSample(slot="12:00", sample_count=0, average_metric=0.0)
        assert sample.sample_count == 0

    def test_slot_at_midnight(self):
        """Test that 00:00 is valid."""
        sample = SlotPerformanceSample(slot="00:00", sample_count=10, average_metric=50.0)
        assert sample.slot == "00:00"

    def test_slot_at_end_of_day(self):
        """Test that 23:59 is valid."""
        sample = SlotPerformanceSample(slot="23:59", sample_count=10, average_metric=50.0)
        assert sample.slot == "23:59"

    def test_slot_is_frozen(self):
        """Test that SlotPerformanceSample is frozen (immutable)."""
        sample = SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=100.0)
        with pytest.raises(AttributeError):
            sample.slot = "13:00"


class TestLearnScheduleSlots:
    """Tests for learn_schedule_slots function."""

    def test_empty_samples_returns_defaults(self):
        """Test that empty samples returns DEFAULT_SCHEDULE_SLOTS."""
        result = learn_schedule_slots([])
        assert result == DEFAULT_SCHEDULE_SLOTS

    def test_insufficient_qualified_samples_returns_defaults(self):
        """Test insufficient qualified samples returns DEFAULT_SCHEDULE_SLOTS."""
        # Only 2 slots meet minimum sample count
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=15, average_metric=100.0),
            SlotPerformanceSample(slot="17:00", sample_count=12, average_metric=90.0),
            SlotPerformanceSample(slot="19:30", sample_count=5, average_metric=110.0),  # Below MIN
        ]
        result = learn_schedule_slots(samples)
        assert result == DEFAULT_SCHEDULE_SLOTS

    def test_samples_below_minimum_ignored(self):
        """Test that samples with sample_count < MIN_SAMPLES_PER_SLOT_TO_LEARN are ignored."""
        # 19:30 has highest average_metric but only 5 samples (< 10)
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(slot="14:00", sample_count=10, average_metric=85.0),
            SlotPerformanceSample(slot="19:30", sample_count=5, average_metric=200.0),  # Ignored
        ]
        result = learn_schedule_slots(samples)
        # Should return top 3 by average_metric from qualified samples
        assert result == ("12:00", "14:00", "17:00")  # Chronological order

    def test_sufficient_qualified_samples_returns_best(self):
        """Test that sufficient qualified samples returns top 3 by average_metric."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=95.0),  # 2nd best
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=100.0),  # Best
            SlotPerformanceSample(slot="14:00", sample_count=10, average_metric=85.0),
        ]
        result = learn_schedule_slots(samples)
        # Top 3 by average_metric: 19:30 (100), 17:00 (95), 14:00 (85)
        # Returned in chronological order: 14:00, 17:00, 19:30
        assert result == ("14:00", "17:00", "19:30")

    def test_result_in_chronological_order(self):
        """Test that result is in chronological order regardless of input order."""
        samples = [
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=100.0),  # Best
            SlotPerformanceSample(slot="14:00", sample_count=10, average_metric=85.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=95.0),
        ]
        result = learn_schedule_slots(samples)
        assert result == ("12:00", "17:00", "19:30")
        # Verify chronological order (not by average_metric)
        assert result[0] < result[1] < result[2]

    def test_exact_minimum_samples_count(self):
        """Test with exactly MIN_SAMPLES_PER_SLOT_TO_LEARN samples."""
        samples = [
            SlotPerformanceSample(
                slot="12:00",
                sample_count=MIN_SAMPLES_PER_SLOT_TO_LEARN,
                average_metric=80.0
            ),
            SlotPerformanceSample(
                slot="17:00",
                sample_count=MIN_SAMPLES_PER_SLOT_TO_LEARN,
                average_metric=90.0
            ),
            SlotPerformanceSample(
                slot="19:30",
                sample_count=MIN_SAMPLES_PER_SLOT_TO_LEARN,
                average_metric=100.0
            ),
        ]
        result = learn_schedule_slots(samples)
        assert result == ("12:00", "17:00", "19:30")

    def test_one_below_minimum_samples_count(self):
        """Test with one sample just below MIN_SAMPLES_PER_SLOT_TO_LEARN."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(
                slot="19:30",
                sample_count=MIN_SAMPLES_PER_SLOT_TO_LEARN - 1,
                average_metric=100.0
            ),
        ]
        result = learn_schedule_slots(samples)
        assert result == DEFAULT_SCHEDULE_SLOTS  # Only 2 qualified

    def test_more_than_needed_samples_returns_top_n(self):
        """Test that when more than slots_needed qualify, only top N are returned."""
        samples = [
            SlotPerformanceSample(slot="06:00", sample_count=10, average_metric=50.0),
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=95.0),  # 2nd best
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=100.0),  # Best
            SlotPerformanceSample(slot="22:00", sample_count=10, average_metric=60.0),
        ]
        result = learn_schedule_slots(samples, slots_needed=3)
        # Top 3: 19:30 (100), 17:00 (95), 12:00 (80)
        # Chronological: 12:00, 17:00, 19:30
        assert result == ("12:00", "17:00", "19:30")
        assert len(result) == 3

    def test_custom_slots_needed(self):
        """Test with custom slots_needed parameter."""
        samples = [
            SlotPerformanceSample(slot="06:00", sample_count=10, average_metric=100.0),  # Best
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=70.0),
        ]
        result = learn_schedule_slots(samples, slots_needed=2)
        # Top 2: 06:00 (100), 12:00 (90)
        assert result == ("06:00", "12:00")
        assert len(result) == 2

    def test_slots_needed_exceeds_qualified_returns_defaults(self):
        """Test that when slots_needed > qualified samples, returns defaults."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=90.0),
        ]
        result = learn_schedule_slots(samples, slots_needed=3)
        assert result == DEFAULT_SCHEDULE_SLOTS

    def test_identical_average_metrics_preserves_input(self):
        """Test handling when multiple slots have identical average_metric."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=90.0),
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=90.0),
        ]
        result = learn_schedule_slots(samples)
        # All have same metric, should return in chronological order
        assert result == ("12:00", "17:00", "19:30")

    def test_float_metrics(self):
        """Test with floating point average_metric values."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=80.5),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=95.3),
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=100.1),
        ]
        result = learn_schedule_slots(samples)
        assert result == ("12:00", "17:00", "19:30")

    def test_negative_average_metric_allowed(self):
        """Test that negative average_metric values are handled correctly."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=-10.0),  # Best
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=-50.0),
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=-30.0),
        ]
        result = learn_schedule_slots(samples)
        # Top 3: 12:00 (-10), 19:30 (-30), 17:00 (-50)
        # Returned in chronological order: 12:00, 17:00, 19:30
        assert result == ("12:00", "17:00", "19:30")

    def test_zero_average_metric(self):
        """Test with zero average_metric values."""
        samples = [
            SlotPerformanceSample(slot="12:00", sample_count=10, average_metric=0.0),
            SlotPerformanceSample(slot="17:00", sample_count=10, average_metric=10.0),  # Best
            SlotPerformanceSample(slot="19:30", sample_count=10, average_metric=5.0),   # 2nd best
        ]
        result = learn_schedule_slots(samples)
        # Top 3: 17:00 (10), 19:30 (5), 12:00 (0)
        # Returned in chronological order: 12:00, 17:00, 19:30
        assert result == ("12:00", "17:00", "19:30")


class TestConstants:
    """Tests for module constants."""

    def test_default_schedule_slots_value(self):
        """Test DEFAULT_SCHEDULE_SLOTS has expected values."""
        assert DEFAULT_SCHEDULE_SLOTS == ("12:00", "17:00", "19:30")
        assert isinstance(DEFAULT_SCHEDULE_SLOTS, tuple)

    def test_min_samples_constant_value(self):
        """Test MIN_SAMPLES_PER_SLOT_TO_LEARN has expected value."""
        assert MIN_SAMPLES_PER_SLOT_TO_LEARN == 10
        assert isinstance(MIN_SAMPLES_PER_SLOT_TO_LEARN, int)
