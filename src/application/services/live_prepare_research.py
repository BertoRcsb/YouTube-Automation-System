"""Orchestration layer for assembling research payloads from collected facts.

This module coordinates optional collectors (own history, Brazilian references,
international references) without making any network calls, validating that
provenance is explicit and vidIQ is opt-in only.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from src.application.services.research.payload import (
    Provenance,
    ResearchPayload,
    ResearchReference,
    VidIQPolicy,
)
from src.domain.value_objects.observed_value import ObservedValue


class OwnHistoryCollector(Protocol):
    """Callable that returns own_metrics from channel history.

    This is a duck-typing protocol: any callable matching this signature
    can be passed as own_history_collector, without needing to inherit
    from this class explicitly.
    """

    def __call__(self, channel_id: str, game: str) -> tuple[tuple[str, ObservedValue[Any]], ...]:
        """Collect own channel metrics for the given channel and game.

        Args:
            channel_id: The YouTube channel ID.
            game: The game title (e.g., "Arma Reforger").

        Returns:
            A tuple of (metric_name, ObservedValue) pairs representing
            own channel metrics.
        """
        ...


_DEFAULT_VIDIQ_POLICY = VidIQPolicy()


def assemble_research_payload(
    *,
    channel_id: str,
    game: str,
    own_history_collector: Callable[[str, str], tuple[tuple[str, ObservedValue[Any]], ...]],
    brazilian_collector: Callable[[str], tuple[ResearchReference, ...]],
    international_collector: Callable[[str], tuple[ResearchReference, ...]],
    vidiq_policy: VidIQPolicy = _DEFAULT_VIDIQ_POLICY,
    vidiq_explicit_order: bool = False,
    required_brazilian: int = 10,
    required_international: int = 10,
) -> ResearchPayload:
    """Assemble a complete research payload from injected collectors.

    This function coordinates three independent collectors and constructs
    a provenance-carrying payload. vidIQ is strictly opt-in: it is never
    automatically enabled, only when both policy.enabled and explicit_order
    are true.

    Args:
        channel_id: The YouTube channel ID.
        game: The game title.
        own_history_collector: Callable that returns own_metrics.
        brazilian_collector: Callable that returns Brazilian references.
        international_collector: Callable that returns international references.
        vidiq_policy: Policy object controlling vidIQ authorization.
        vidiq_explicit_order: Whether the user explicitly ordered vidIQ usage.
        required_brazilian: Minimum number of Brazilian references required.
        required_international: Minimum number of international references required.

    Returns:
        A ResearchPayload with collected metrics and references.

    Raises:
        ValueError: If the reference counts do not meet the requirements,
                   propagated from payload.require_reference_counts().
    """
    # Collect metrics and references from all sources
    own_metrics = own_history_collector(channel_id, game)
    brazilian_references = brazilian_collector(game)
    international_references = international_collector(game)

    # Determine if vidIQ is authorized
    vidiq_used = vidiq_policy.authorize(vidiq_explicit_order)

    # Build provenance: combine from all collected references + own history + vidIQ if used
    provenance_list: list[Provenance] = []

    # Add provenance from each reference
    for ref in brazilian_references + international_references:
        if ref.url:
            provenance_list.append(
                Provenance(
                    source=ref.channel_id,
                    observed_at=ref.observed_at,
                    url=ref.url,
                )
            )

    # Add own channel history provenance
    now_utc = datetime.now(UTC)
    provenance_list.append(
        Provenance(
            source="own_channel_history",
            observed_at=now_utc,
        )
    )

    # Add vidIQ provenance if authorized
    if vidiq_used:
        provenance_list.append(
            Provenance(
                source="vidiq",
                observed_at=now_utc,
            )
        )

    # Construct the payload
    payload = ResearchPayload(
        channel_id=channel_id,
        game=game,
        own_metrics=own_metrics,
        brazilian_references=brazilian_references,
        international_references=international_references,
        provenance=tuple(provenance_list),
        vidiq_used=vidiq_used,
    )

    # Validate reference counts
    payload.require_reference_counts(
        brazilian=required_brazilian,
        international=required_international,
    )

    return payload


def classify_pve_pvp(game_mode_description: str) -> str:
    """Classify a game mode as PVE, PVP, MIXED, or UNKNOWN.

    Performs case-insensitive matching on the description string.
    Returns the determined classification without inventing modes
    that are not explicitly mentioned.

    Args:
        game_mode_description: A free-form string describing the game mode
                             (e.g., "PvE cooperativo", "PvP competitivo").

    Returns:
        One of: "PVE", "PVP", "MIXED", "UNKNOWN"
    """
    description_lower = game_mode_description.lower()
    has_pve = "pve" in description_lower
    has_pvp = "pvp" in description_lower

    if has_pve and has_pvp:
        return "MIXED"
    if has_pve:
        return "PVE"
    if has_pvp:
        return "PVP"
    return "UNKNOWN"


def adapt_message_for_mode(base_message: str, mode: str) -> str:
    """Adapt a message based on the classified game mode.

    This function never promises a mode the game does not have.
    For PVE and PVP, it appends mode-specific context. For all other
    modes (MIXED, UNKNOWN), it returns the message unchanged.

    Args:
        base_message: The base message to potentially adapt.
        mode: One of: "PVE", "PVP", "MIXED", "UNKNOWN".

    Returns:
        The adapted message (base_message unchanged for MIXED/UNKNOWN).
    """
    if mode == "PVE":
        return (
            base_message
            + " Relaxa e joga no seu ritmo — aqui no servidor é PvE, sem pressão de PvP."
        )
    if mode == "PVP":
        return base_message + " Quer competir de verdade? Aqui tem PvP de respeito."
    # For MIXED, UNKNOWN, or any other value, return unchanged
    return base_message
