"""Tests for ThumbnailIntent contract and redaction logic."""

import pytest
from datetime import datetime, timezone

from src.application.services.thumbnail_studio.intent import (
    ThumbnailIntent,
    InvalidThumbnailIntentError,
    redact_for_retention,
)


class TestThumbnailIntentCreation:
    """Test valid ThumbnailIntent creation."""

    def test_valid_intent_minimal(self) -> None:
        """Create a valid intent with minimal required fields."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            frame_refs=("00:12:34",),
            provider="dall-e-3",
            model="dall-e-3",
            created_at=created_at,
        )
        assert intent.prompt == "A fiery Arma Reforger soldier"
        assert intent.frame_refs == ("00:12:34",)
        assert intent.provider == "dall-e-3"
        assert intent.model == "dall-e-3"
        assert intent.created_at == created_at
        assert intent.negative_prompt == ""
        assert intent.seed is None
        assert intent.transformations == ()
        assert intent.source_hashes == ()
        assert intent.researched_patterns == ()
        assert intent.visual_identity_refs == ()

    def test_valid_intent_full(self) -> None:
        """Create a valid intent with all fields specified."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            negative_prompt="cartoon, low detail, blurry",
            frame_refs=("00:12:34", "00:45:21"),
            source_hashes=("abc123", "def456"),
            visual_identity_refs=("arma_logo", "ps5_badge"),
            researched_patterns=("strong_pattern_001", "strong_pattern_002"),
            provider="dall-e-3",
            model="dall-e-3",
            seed=42,
            transformations=("crop_16_9", "brightness_boost"),
            created_at=created_at,
        )
        assert intent.prompt == "A fiery Arma Reforger soldier"
        assert intent.negative_prompt == "cartoon, low detail, blurry"
        assert len(intent.frame_refs) == 2
        assert len(intent.source_hashes) == 2
        assert len(intent.visual_identity_refs) == 2
        assert len(intent.researched_patterns) == 2
        assert intent.seed == 42
        assert len(intent.transformations) == 2

    def test_intent_is_frozen(self) -> None:
        """Verify that ThumbnailIntent is frozen (immutable)."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            frame_refs=("00:12:34",),
            provider="dall-e-3",
            model="dall-e-3",
            created_at=created_at,
        )
        with pytest.raises(AttributeError):
            intent.prompt = "Different prompt"  # type: ignore


class TestThumbnailIntentValidation:
    """Test ThumbnailIntent validation rules."""

    def test_empty_prompt_raises(self) -> None:
        """Empty prompt should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="prompt must be non-empty"):
            ThumbnailIntent(
                prompt="",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="dall-e-3",
                created_at=created_at,
            )

    def test_whitespace_only_prompt_raises(self) -> None:
        """Whitespace-only prompt should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="prompt must be non-empty"):
            ThumbnailIntent(
                prompt="   ",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="dall-e-3",
                created_at=created_at,
            )

    def test_empty_frame_refs_raises(self) -> None:
        """Empty frame_refs should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(
            InvalidThumbnailIntentError,
            match="frame_refs must be non-empty.*at least one real frame is required",
        ):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=(),
                provider="dall-e-3",
                model="dall-e-3",
                created_at=created_at,
            )

    def test_empty_provider_raises(self) -> None:
        """Empty provider should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="provider must be non-empty"):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="",
                model="dall-e-3",
                created_at=created_at,
            )

    def test_whitespace_only_provider_raises(self) -> None:
        """Whitespace-only provider should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="provider must be non-empty"):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="  ",
                model="dall-e-3",
                created_at=created_at,
            )

    def test_empty_model_raises(self) -> None:
        """Empty model should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="model must be non-empty"):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="",
                created_at=created_at,
            )

    def test_whitespace_only_model_raises(self) -> None:
        """Whitespace-only model should raise InvalidThumbnailIntentError."""
        created_at = datetime.now(tz=timezone.utc)
        with pytest.raises(InvalidThumbnailIntentError, match="model must be non-empty"):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="  ",
                created_at=created_at,
            )

    def test_naive_created_at_raises(self) -> None:
        """Naive (non-timezone-aware) created_at should raise InvalidThumbnailIntentError."""
        naive_dt = datetime.now()  # No timezone
        with pytest.raises(
            InvalidThumbnailIntentError, match="created_at must be timezone-aware"
        ):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="dall-e-3",
                created_at=naive_dt,
            )

    def test_none_created_at_raises(self) -> None:
        """None created_at should raise InvalidThumbnailIntentError."""
        with pytest.raises(InvalidThumbnailIntentError, match="created_at is required"):
            ThumbnailIntent(
                prompt="A fiery Arma Reforger soldier",
                frame_refs=("00:12:34",),
                provider="dall-e-3",
                model="dall-e-3",
                created_at=None,  # type: ignore
            )


class TestRedactForRetention:
    """Test redact_for_retention function."""

    def test_redact_removes_transient_fields(self) -> None:
        """redact_for_retention should remove prompt, negative_prompt, and frame_refs."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            negative_prompt="cartoon, low detail, blurry",
            frame_refs=("00:12:34", "00:45:21"),
            source_hashes=("abc123", "def456"),
            visual_identity_refs=("arma_logo", "ps5_badge"),
            researched_patterns=("strong_pattern_001",),
            provider="dall-e-3",
            model="dall-e-3",
            seed=42,
            transformations=("crop_16_9",),
            created_at=created_at,
        )
        redacted = redact_for_retention(intent)

        # Ensure transient fields are NOT present
        assert "prompt" not in redacted
        assert "negative_prompt" not in redacted
        assert "frame_refs" not in redacted

    def test_redact_retains_essential_fields(self) -> None:
        """redact_for_retention should retain essential fields."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            negative_prompt="cartoon, low detail, blurry",
            frame_refs=("00:12:34",),
            source_hashes=("abc123", "def456"),
            visual_identity_refs=("arma_logo",),
            researched_patterns=("strong_pattern_001", "strong_pattern_002"),
            provider="dall-e-3",
            model="dall-e-3",
            seed=42,
            transformations=("crop_16_9",),
            created_at=created_at,
        )
        redacted = redact_for_retention(intent)

        # Ensure essential fields ARE present
        assert "source_hashes" in redacted
        assert "researched_patterns" in redacted
        assert "provider" in redacted
        assert "model" in redacted
        assert "seed" in redacted
        assert "created_at" in redacted

        # Verify values
        assert redacted["source_hashes"] == ("abc123", "def456")
        assert redacted["researched_patterns"] == ("strong_pattern_001", "strong_pattern_002")
        assert redacted["provider"] == "dall-e-3"
        assert redacted["model"] == "dall-e-3"
        assert redacted["seed"] == 42
        assert redacted["created_at"] == created_at.isoformat()

    def test_redact_preserves_created_at_as_isoformat(self) -> None:
        """redact_for_retention should convert created_at to ISO format string."""
        created_at = datetime(2026, 11, 10, 15, 30, 45, tzinfo=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            frame_refs=("00:12:34",),
            source_hashes=("abc123",),
            provider="dall-e-3",
            model="dall-e-3",
            created_at=created_at,
        )
        redacted = redact_for_retention(intent)

        assert isinstance(redacted["created_at"], str)
        assert redacted["created_at"] == "2026-11-10T15:30:45+00:00"

    def test_redact_with_minimal_intent(self) -> None:
        """redact_for_retention should work with minimal intent."""
        created_at = datetime.now(tz=timezone.utc)
        intent = ThumbnailIntent(
            prompt="A fiery Arma Reforger soldier",
            frame_refs=("00:12:34",),
            provider="dall-e-3",
            model="dall-e-3",
            created_at=created_at,
        )
        redacted = redact_for_retention(intent)

        assert len(redacted) == 6
        assert redacted["source_hashes"] == ()
        assert redacted["researched_patterns"] == ()
        assert redacted["provider"] == "dall-e-3"
        assert redacted["model"] == "dall-e-3"
        assert redacted["seed"] is None
        assert "prompt" not in redacted
