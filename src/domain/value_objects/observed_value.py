from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, TypedDict, TypeVar, Unpack

T = TypeVar("T")


class InvalidObservedValueError(ValueError):
    """Raised when an ObservedValue validation fails."""

    pass


@dataclass(frozen=True)
class ObservedValue[T]:
    """
    Immutable value object representing an observed, measured, derived, or hypothetical value
    with complete provenance tracking.

    Invariants:
    - status must be one of: MEASURED, DERIVED, OBSERVED_CORRELATION, HYPOTHESIS, UNAVAILABLE
    - value must be None if and only if status is UNAVAILABLE
    - observed_at, if provided, must be timezone-aware
    - sample_size, if provided, must be >= 0
    - evidence_ids and limitations are immutable tuples

    Categories:
    - MEASURED: direct observation from authoritative source (e.g., YouTube Analytics)
    - DERIVED: calculated or aggregated from measured values
    - OBSERVED_CORRELATION: pattern observed across multiple data points
    - HYPOTHESIS: educated guess pending validation
    - UNAVAILABLE: data not available; value must be None
    """

    status: Literal["MEASURED", "DERIVED", "OBSERVED_CORRELATION", "HYPOTHESIS", "UNAVAILABLE"]
    value: T | None
    unit: str | None = None
    source: str | None = None
    observed_at: datetime | None = None
    market: str | None = None
    language: str | None = None
    game: str | None = None
    mode: str | None = None
    format: str | None = None
    window: str | None = None
    sample_size: int | None = None
    evidence_ids: tuple[str, ...] = field(default_factory=tuple)
    limitations: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        """Validate all fields after initialization."""
        self._validate()

    def _validate(self) -> None:
        """Perform all validations. Raises InvalidObservedValueError on failure."""
        # Validate status
        valid_statuses = {
            "MEASURED",
            "DERIVED",
            "OBSERVED_CORRELATION",
            "HYPOTHESIS",
            "UNAVAILABLE",
        }
        if self.status not in valid_statuses:
            raise InvalidObservedValueError(
                f"status must be one of {valid_statuses}, got '{self.status}'"
            )

        # Validate value and status relationship
        if self.status == "UNAVAILABLE":
            if self.value is not None:
                raise InvalidObservedValueError("value must be None when status is UNAVAILABLE")
        else:
            if self.value is None:
                raise InvalidObservedValueError(
                    f"value must not be None when status is '{self.status}'"
                )

        # Validate observed_at is timezone-aware if provided
        if self.observed_at is not None:
            if not isinstance(self.observed_at, datetime):
                raise InvalidObservedValueError("observed_at must be a datetime object")
            if self.observed_at.tzinfo is None:
                raise InvalidObservedValueError("observed_at must be timezone-aware")

        # Validate sample_size is non-negative if provided
        if self.sample_size is not None:
            if not isinstance(self.sample_size, int):
                raise InvalidObservedValueError("sample_size must be an integer")
            if self.sample_size < 0:
                raise InvalidObservedValueError("sample_size must be >= 0")


class _LegacyFormat(TypedDict, total=False):
    format: str | None


def unavailable(
    unit: str | None = None,
    source: str | None = None,
    observed_at: datetime | None = None,
    market: str | None = None,
    language: str | None = None,
    game: str | None = None,
    mode: str | None = None,
    video_format: str | None = None,
    window: str | None = None,
    sample_size: int | None = None,
    evidence_ids: tuple[str, ...] | None = None,
    limitations: tuple[str, ...] | None = None,
    **legacy: Unpack[_LegacyFormat],
) -> ObservedValue:
    """
    Convenience function to create an ObservedValue with status UNAVAILABLE.

    Returns an instance with status="UNAVAILABLE", value=None, and all provided
    provenance fields. Fields that represent provenance can still be useful to
    record even when the value itself is unavailable.
    """
    if set(legacy) - {"format"}:
        raise TypeError("unexpected keyword argument")
    if "format" in legacy:
        if video_format is not None:
            raise TypeError("format and video_format cannot both be supplied")
        video_format = legacy["format"]
    return ObservedValue(
        status="UNAVAILABLE",
        value=None,
        unit=unit,
        source=source,
        observed_at=observed_at,
        market=market,
        language=language,
        game=game,
        mode=mode,
        format=video_format,
        window=window,
        sample_size=sample_size,
        evidence_ids=evidence_ids or (),
        limitations=limitations or (),
    )
