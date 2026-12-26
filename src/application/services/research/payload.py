"""Factual research contracts used by live preparation.

This module is deliberately provider agnostic: collectors supply observations,
while this layer validates provenance and keeps unavailable values explicit.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from src.domain.value_objects.observed_value import ObservedValue, unavailable


@dataclass(frozen=True)
class Provenance:
    source: str
    observed_at: datetime
    url: str | None = None
    evidence_id: str | None = None

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("provenance source must not be empty")
        if self.observed_at.tzinfo is None:
            raise ValueError("provenance observed_at must be timezone-aware")


@dataclass(frozen=True)
class ResearchReference:
    channel_id: str
    video_id: str
    market: str
    title: str
    url: str
    observed_at: datetime
    metrics: tuple[tuple[str, ObservedValue[Any]], ...] = ()
    mode: str | None = None

    def __post_init__(self) -> None:
        if not self.channel_id or not self.video_id or not self.title:
            raise ValueError("reference identifiers and title are required")
        if self.market not in {"BR", "INTERNATIONAL"}:
            raise ValueError("market must be BR or INTERNATIONAL")
        if self.observed_at.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")


@dataclass(frozen=True)
class ResearchPayload:
    """Immutable, provenance-carrying research result.

    The payload does not call remote services. It only accepts collected facts.
    """

    channel_id: str
    game: str
    own_metrics: tuple[tuple[str, ObservedValue[Any]], ...] = ()
    brazilian_references: tuple[ResearchReference, ...] = ()
    international_references: tuple[ResearchReference, ...] = ()
    provenance: tuple[Provenance, ...] = ()
    cohorts: tuple[Any, ...] = ()
    vidiq_used: bool = False

    def __post_init__(self) -> None:
        if not self.channel_id or not self.game:
            raise ValueError("channel_id and game are required")
        if self.vidiq_used and not any(p.source.lower() == "vidiq" for p in self.provenance):
            raise ValueError("vidIQ usage requires explicit provenance")

    @property
    def references(self) -> tuple[ResearchReference, ...]:
        return self.brazilian_references + self.international_references

    def require_reference_counts(self, *, brazilian: int = 10, international: int = 10) -> None:
        if (
            len(self.brazilian_references) < brazilian
            or len(self.international_references) < international
        ):
            raise ValueError(
                "research requires the configured BR and international reference counts"
            )


def unavailable_metric(
    *, source: str, metric: str, observed_at: datetime | None = None
) -> ObservedValue[None]:
    """Represent absent data without converting it to zero."""
    return unavailable(
        source=source, observed_at=observed_at, limitations=(f"{metric}_unavailable",)
    )


@dataclass(frozen=True)
class VidIQPolicy:
    enabled: bool = False

    def authorize(self, explicit_order: bool) -> bool:
        return self.enabled and explicit_order


def collect_with_optional_vidiq(
    collector: Callable[[], ResearchPayload], *, policy: VidIQPolicy, explicit_order: bool = False
) -> ResearchPayload:
    """Run the normal collector; vidIQ is an optional enrichment, never a gate."""
    # The collector is intentionally the only operation here; integrations may
    # enrich its payload when authorize() is true, but failures must not block it.
    return collector()
