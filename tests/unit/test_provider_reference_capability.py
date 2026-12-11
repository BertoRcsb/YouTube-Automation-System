import pytest

from src.application.services.thumbnail_studio.provider_reference_capability import (
    ProviderCannotReceiveReferenceError,
    ProviderReferenceCapability,
    assert_provider_can_receive_reference,
    disable_provider_for_ignoring_reference,
    is_competitor_asset_usable_as_reference,
)


class TestProviderReferenceCapability:
    """Test the ProviderReferenceCapability dataclass."""

    def test_create_with_valid_data(self) -> None:
        """Test creating a capability with valid data."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        assert cap.provider_name == "dalle3"
        assert cap.supports_image_reference_input is True
        assert cap.disabled_reason is None

    def test_create_with_disabled_reason(self) -> None:
        """Test creating a capability with a disabled reason."""
        cap = ProviderReferenceCapability(
            provider_name="midjourney",
            supports_image_reference_input=True,
            disabled_reason="Ignored reference on 2026-11-05",
        )
        assert cap.provider_name == "midjourney"
        assert cap.supports_image_reference_input is True
        assert cap.disabled_reason == "Ignored reference on 2026-11-05"

    def test_create_with_empty_provider_name_raises(self) -> None:
        """Test that empty provider_name raises ValueError."""
        with pytest.raises(ValueError, match="provider_name must not be empty"):
            ProviderReferenceCapability(
                provider_name="",
                supports_image_reference_input=True,
            )

    def test_dataclass_is_frozen(self) -> None:
        """Test that the dataclass is immutable."""
        cap = ProviderReferenceCapability(
            provider_name="test_provider",
            supports_image_reference_input=True,
        )
        with pytest.raises(Exception):  # FrozenInstanceError from dataclass
            cap.provider_name = "new_name"  # type: ignore


class TestAssertProviderCanReceiveReference:
    """Test the assert_provider_can_receive_reference function."""

    def test_no_support_raises(self) -> None:
        """Test that provider without support raises ProviderCannotReceiveReferenceError."""
        cap = ProviderReferenceCapability(
            provider_name="stable_diffusion",
            supports_image_reference_input=False,
        )
        with pytest.raises(ProviderCannotReceiveReferenceError) as exc_info:
            assert_provider_can_receive_reference(cap)
        assert "stable_diffusion" in str(exc_info.value)
        assert "does not support image reference input" in str(exc_info.value)

    def test_disabled_reason_set_raises(self) -> None:
        """Test that provider with disabled_reason raises, even with support."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
            disabled_reason="Ignored reference in previous test",
        )
        with pytest.raises(ProviderCannotReceiveReferenceError) as exc_info:
            assert_provider_can_receive_reference(cap)
        assert "dalle3" in str(exc_info.value)
        assert "disabled for ignoring references" in str(exc_info.value)
        assert "Ignored reference in previous test" in str(exc_info.value)

    def test_supported_and_enabled_passes(self) -> None:
        """Test that a supported and enabled provider passes without raising."""
        cap = ProviderReferenceCapability(
            provider_name="midjourney",
            supports_image_reference_input=True,
            disabled_reason=None,
        )
        # Should not raise
        assert_provider_can_receive_reference(cap)

    def test_supported_and_enabled_no_disabled_reason_passes(self) -> None:
        """Test that a supported provider without disabled_reason passes."""
        cap = ProviderReferenceCapability(
            provider_name="claude_vision",
            supports_image_reference_input=True,
        )
        # Should not raise
        assert_provider_can_receive_reference(cap)


class TestDisableProviderForIgnoringReference:
    """Test the disable_provider_for_ignoring_reference function."""

    def test_creates_new_instance(self) -> None:
        """Test that the function returns a new instance (not mutating)."""
        original = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        disabled = disable_provider_for_ignoring_reference(
            original, evidence="Generated unrelated image on 2026-11-05"
        )
        # Original should be unchanged
        assert original.disabled_reason is None
        # New instance should have the reason
        assert disabled.disabled_reason == "Generated unrelated image on 2026-11-05"

    def test_preserves_provider_name(self) -> None:
        """Test that provider_name is preserved."""
        original = ProviderReferenceCapability(
            provider_name="test_provider",
            supports_image_reference_input=True,
        )
        disabled = disable_provider_for_ignoring_reference(
            original, evidence="Some evidence"
        )
        assert disabled.provider_name == "test_provider"

    def test_preserves_supports_flag(self) -> None:
        """Test that supports_image_reference_input is preserved."""
        original = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        disabled = disable_provider_for_ignoring_reference(
            original, evidence="Some evidence"
        )
        assert disabled.supports_image_reference_input is True

    def test_empty_evidence_raises_value_error(self) -> None:
        """Test that empty evidence string raises ValueError."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        with pytest.raises(ValueError, match="evidence must not be empty"):
            disable_provider_for_ignoring_reference(cap, evidence="")

    def test_whitespace_only_evidence_raises_value_error(self) -> None:
        """Test that whitespace-only evidence raises ValueError."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        with pytest.raises(ValueError, match="evidence must not be empty"):
            disable_provider_for_ignoring_reference(cap, evidence="   ")

    def test_evidence_is_stripped(self) -> None:
        """Test that evidence is stripped of leading/trailing whitespace."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
        )
        disabled = disable_provider_for_ignoring_reference(cap, evidence="  test  ")
        assert disabled.disabled_reason == "test"

    def test_disabling_already_disabled_provider(self) -> None:
        """Test disabling a provider that is already disabled."""
        cap = ProviderReferenceCapability(
            provider_name="dalle3",
            supports_image_reference_input=True,
            disabled_reason="Old reason",
        )
        disabled = disable_provider_for_ignoring_reference(
            cap, evidence="New reason"
        )
        # Should update the reason
        assert disabled.disabled_reason == "New reason"
        assert disabled.provider_name == "dalle3"


class TestIsCompetitorAssetUsableAsReference:
    """Test the is_competitor_asset_usable_as_reference function."""

    def test_own_channel_asset_returns_true(self) -> None:
        """Test that own-channel assets are usable as references."""
        result = is_competitor_asset_usable_as_reference(is_own_channel_asset=True)
        assert result is True

    def test_competitor_asset_returns_false(self) -> None:
        """Test that competitor assets are NOT usable as references."""
        result = is_competitor_asset_usable_as_reference(is_own_channel_asset=False)
        assert result is False

    def test_function_accepts_keyword_argument(self) -> None:
        """Test that the function requires keyword-only argument."""
        # Should work with keyword
        is_competitor_asset_usable_as_reference(is_own_channel_asset=True)
        # Should fail with positional argument
        with pytest.raises(TypeError):
            is_competitor_asset_usable_as_reference(True)  # type: ignore
