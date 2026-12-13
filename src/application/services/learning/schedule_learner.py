"""Schedule learner module for optimizing publication slots based on observed performance."""

from dataclasses import dataclass
from typing import Sequence
import re


DEFAULT_SCHEDULE_SLOTS: tuple[str, ...] = ("12:00", "17:00", "19:30")
MIN_SAMPLES_PER_SLOT_TO_LEARN: int = 10


class InvalidSlotSampleError(ValueError):
    """Raised when a SlotPerformanceSample has invalid data."""
    pass


@dataclass(frozen=True)
class SlotPerformanceSample:
    """Immutable sample of a publication slot's performance.

    Attributes:
        slot: Time in HH:MM format (e.g., "12:00")
        sample_count: Number of observations (must be >= 0)
        average_metric: Average metric value (e.g., average views per hour)
    """
    slot: str
    sample_count: int
    average_metric: float

    def __post_init__(self) -> None:
        """Validate slot format and sample_count after initialization."""
        # Validate slot format (HH:MM)
        if not re.match(r'^([01]\d|2[0-3]):[0-5]\d$', self.slot):
            raise InvalidSlotSampleError(
                f"Invalid slot format: '{self.slot}'. Expected HH:MM (e.g., '12:00')"
            )

        # Validate sample_count >= 0
        if self.sample_count < 0:
            raise InvalidSlotSampleError(
                f"sample_count must be >= 0, got {self.sample_count}"
            )


def learn_schedule_slots(
    samples: Sequence[SlotPerformanceSample],
    *,
    slots_needed: int = 3
) -> tuple[str, ...]:
    """Learn optimal schedule slots from performance samples.

    Filters samples by minimum observation count, sorts by performance,
    and returns slots in chronological order. Falls back to default slots
    if insufficient qualifying samples.

    Args:
        samples: Sequence of SlotPerformanceSample objects
        slots_needed: Number of slots to return (default 3)

    Returns:
        Tuple of slot strings in chronological (HH:MM) order

    Logic:
        1. Filter samples where sample_count >= MIN_SAMPLES_PER_SLOT_TO_LEARN
        2. If filtered count < slots_needed: return DEFAULT_SCHEDULE_SLOTS
        3. Otherwise: sort by average_metric (descending), take top slots_needed,
           and return them in chronological order
    """
    # Filter samples with sufficient observations
    qualified_samples = [
        s for s in samples
        if s.sample_count >= MIN_SAMPLES_PER_SLOT_TO_LEARN
    ]

    # Fallback to defaults if insufficient qualified samples
    if len(qualified_samples) < slots_needed:
        return DEFAULT_SCHEDULE_SLOTS

    # Sort by average_metric descending and take top slots_needed
    top_samples = sorted(
        qualified_samples,
        key=lambda s: s.average_metric,
        reverse=True
    )[:slots_needed]

    # Sort by slot time (chronological order) and return
    sorted_slots = sorted(
        top_samples,
        key=lambda s: s.slot
    )

    return tuple(s.slot for s in sorted_slots)
