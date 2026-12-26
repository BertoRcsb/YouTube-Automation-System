"""Tests for fidelity gate judgment."""

from dataclasses import FrozenInstanceError

import pytest

from src.application.services.thumbnail_studio.fidelity_gate import (
    MIN_REFERENCE_SIMILARITY,
    GenericThemeRejectedError,
    MissingReferenceError,
    judge_fidelity,
    reject_generic_theme,
)


class TestJudgeFidelity:
    """Test the judge_fidelity function."""

    def test_missing_reference_always_raises(self):
        """has_real_reference=False always raises MissingReferenceError."""
        with pytest.raises(MissingReferenceError):
            judge_fidelity(
                similarity_score=0.9,
                has_real_reference=False,
                provider_honored_reference=True,
            )

    def test_missing_reference_raises_even_with_zero_score(self):
        """Fail-closed: no reference means no approval possibility at all."""
        with pytest.raises(MissingReferenceError):
            judge_fidelity(
                similarity_score=0.0,
                has_real_reference=False,
                provider_honored_reference=True,
            )

    def test_provider_ignored_reference_rejects_high_score(self):
        """provider_honored_reference=False rejects even with score=0.95."""
        verdict = judge_fidelity(
            similarity_score=0.95,
            has_real_reference=True,
            provider_honored_reference=False,
        )
        assert verdict.approved is False
        assert verdict.reason == "provider_ignored_reference"
        assert verdict.similarity_score == 0.95

    def test_provider_ignored_reference_rejects_threshold_score(self):
        """provider_honored_reference=False rejects at minimum threshold."""
        verdict = judge_fidelity(
            similarity_score=MIN_REFERENCE_SIMILARITY,
            has_real_reference=True,
            provider_honored_reference=False,
        )
        assert verdict.approved is False
        assert verdict.reason == "provider_ignored_reference"

    def test_score_above_threshold_approves(self):
        """similarity_score >= MIN_REFERENCE_SIMILARITY with honoring provider approves."""
        verdict = judge_fidelity(
            similarity_score=MIN_REFERENCE_SIMILARITY,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        assert verdict.approved is True
        assert verdict.reason == "fidelity_ok"
        assert verdict.similarity_score == MIN_REFERENCE_SIMILARITY

    def test_score_above_threshold_by_tiny_margin_approves(self):
        """Even tiny margin above threshold approves."""
        verdict = judge_fidelity(
            similarity_score=MIN_REFERENCE_SIMILARITY + 0.001,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        assert verdict.approved is True
        assert verdict.reason == "fidelity_ok"

    def test_score_just_below_threshold_rejects(self):
        """similarity_score just below threshold rejects."""
        verdict = judge_fidelity(
            similarity_score=MIN_REFERENCE_SIMILARITY - 0.001,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        assert verdict.approved is False
        assert verdict.reason == "below_similarity_threshold"

    def test_score_zero_rejects(self):
        """score=0.0 with reference and honoring provider rejects."""
        verdict = judge_fidelity(
            similarity_score=0.0,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        assert verdict.approved is False
        assert verdict.reason == "below_similarity_threshold"

    def test_score_one_approves(self):
        """Perfect score approves."""
        verdict = judge_fidelity(
            similarity_score=1.0,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        assert verdict.approved is True
        assert verdict.reason == "fidelity_ok"

    def test_score_negative_raises_value_error(self):
        """similarity_score < 0 raises ValueError."""
        with pytest.raises(ValueError, match="similarity_score must be between 0 and 1"):
            judge_fidelity(
                similarity_score=-0.1,
                has_real_reference=True,
                provider_honored_reference=True,
            )

    def test_score_above_one_raises_value_error(self):
        """similarity_score > 1 raises ValueError."""
        with pytest.raises(ValueError, match="similarity_score must be between 0 and 1"):
            judge_fidelity(
                similarity_score=1.1,
                has_real_reference=True,
                provider_honored_reference=True,
            )

    def test_verdict_is_frozen(self):
        """FidelityVerdict is immutable."""
        verdict = judge_fidelity(
            similarity_score=0.8,
            has_real_reference=True,
            provider_honored_reference=True,
        )
        with pytest.raises(FrozenInstanceError):  # frozen=True raises FrozenInstanceError
            verdict.approved = False


class TestRejectGenericTheme:
    """Test the reject_generic_theme function."""

    def test_empty_string_raises(self):
        """Empty prompt text raises GenericThemeRejectedError."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("")

    def test_whitespace_only_raises(self):
        """Whitespace-only prompt raises after normalization."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("   ")

    def test_generic_gaming_thumbnail_raises(self):
        """Generic 'gaming thumbnail' is rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("gaming thumbnail")

    def test_generic_youtube_thumbnail_raises(self):
        """Generic 'youtube thumbnail' is rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("youtube thumbnail")

    def test_generic_epic_gameplay_raises(self):
        """Generic 'epic gameplay' is rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("epic gameplay")

    def test_generic_video_thumbnail_raises(self):
        """Generic 'video thumbnail' is rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("video thumbnail")

    def test_generic_theme_case_insensitive(self):
        """Generic theme matching is case-insensitive."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("GAMING THUMBNAIL")

    def test_generic_theme_with_leading_trailing_spaces(self):
        """Generic theme with extra spaces is still rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("  gaming thumbnail  ")

    def test_generic_theme_mixed_case(self):
        """Mixed case generic theme is rejected."""
        with pytest.raises(GenericThemeRejectedError):
            reject_generic_theme("GaMinG ThUmBnAiL")

    def test_specific_arma_theme_allowed(self):
        """Specific Arma Reforger concept is not rejected."""
        # Should not raise
        reject_generic_theme("sniper na laje em arma reforger ps5 servidor j4ckass")

    def test_specific_gameplay_detail_allowed(self):
        """Specific gameplay detail with context is allowed."""
        # Should not raise
        reject_generic_theme("clutch 1v5 tactical gameplay moment")

    def test_specific_game_title_allowed(self):
        """Specific game title with detail is allowed."""
        # Should not raise
        reject_generic_theme("Gran Turismo 7 wet weather rain")

    def test_generic_theme_substring_not_rejected(self):
        """Substring of generic theme (with additions) is not rejected."""
        # "gaming thumbnail is cool" contains "gaming thumbnail" but isn't exact match
        reject_generic_theme("gaming thumbnail is cool")  # Should not raise
