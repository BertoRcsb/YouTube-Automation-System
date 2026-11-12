from __future__ import annotations

from dataclasses import dataclass, replace


class ProviderCannotReceiveReferenceError(ValueError):
    """Raised when a provider cannot receive a visual reference (image bytes)."""

    pass


@dataclass(frozen=True)
class ProviderReferenceCapability:
    """
    Represents a provider's capability to accept visual reference images.

    Attributes:
        provider_name: Name of the image generation provider (must not be empty).
        supports_image_reference_input: Whether the provider accepts image bytes
            (not just text prompts) when generating images.
        disabled_reason: If not None, the provider is disabled from accepting references
            due to prior evidence that it ignores them. Contains the evidence string.
    """

    provider_name: str
    supports_image_reference_input: bool
    disabled_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.provider_name:
            raise ValueError("provider_name must not be empty")


def assert_provider_can_receive_reference(capability: ProviderReferenceCapability) -> None:
    """
    Assert that a provider can receive a visual reference image.

    Raises ProviderCannotReceiveReferenceError if:
    - The provider does not support image reference input, OR
    - The provider has been disabled due to prior evidence of ignoring references.

    Args:
        capability: The provider's reference capability record.

    Raises:
        ProviderCannotReceiveReferenceError: If the provider cannot or is not allowed
            to receive reference images.
    """
    if not capability.supports_image_reference_input:
        raise ProviderCannotReceiveReferenceError(
            f"Provider '{capability.provider_name}' does not support image reference input"
        )

    if capability.disabled_reason is not None:
        raise ProviderCannotReceiveReferenceError(
            f"Provider '{capability.provider_name}' is disabled for ignoring references: {capability.disabled_reason}"
        )


def disable_provider_for_ignoring_reference(
    capability: ProviderReferenceCapability, *, evidence: str
) -> ProviderReferenceCapability:
    """
    Disable a provider due to evidence that it ignores visual references.

    Returns a new ProviderReferenceCapability instance with the disabled_reason set.
    The provider_name and supports_image_reference_input are preserved.

    Args:
        capability: The current capability record.
        evidence: Non-empty description of the evidence (e.g., "Ignored reference on 2026-11-10, generated unrelated image").

    Returns:
        A new ProviderReferenceCapability with disabled_reason set.

    Raises:
        ValueError: If evidence is empty.
    """
    if not evidence or not evidence.strip():
        raise ValueError("evidence must not be empty")

    return replace(capability, disabled_reason=evidence.strip())


def is_competitor_asset_usable_as_reference(*, is_own_channel_asset: bool) -> bool:
    """
    Determine if an asset can be used as a visual reference for image generation.

    Competitor assets (thumbnails/frames from competing channels) MUST NEVER be used
    as visual references passed to image generation providers. Such assets can only serve
    as textual evidence of visual patterns (handled elsewhere).

    Own-channel assets (real frames from Ronan's videos) can be used as references.

    Args:
        is_own_channel_asset: True if the asset comes from the channel being optimized,
            False if it comes from a competitor.

    Returns:
        True if the asset can be used as a visual reference, False otherwise.
    """
    return is_own_channel_asset
