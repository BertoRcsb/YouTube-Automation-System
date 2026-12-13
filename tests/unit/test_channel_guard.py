"""
Tests for the channel guard validator module.

Covers:
- Identical channels don't raise
- Different channels raise ChannelMismatchError with both IDs in message
- Empty expected_channel_id raises ValueError
- Empty authenticated_channel_id raises ValueError
- assert_expected_channel_for_intent passes when all 3 IDs match
- assert_expected_channel_for_intent raises if only intent_channel_id diverges
- assert_expected_channel_for_intent raises if authenticated_channel_id diverges
"""

import pytest

from src.application.services.publication.channel_guard import (
    ChannelMismatchError,
    assert_expected_channel,
    assert_expected_channel_for_intent,
)


class TestAssertExpectedChannel:
    """Tests for assert_expected_channel function."""

    def test_identical_channels_do_not_raise(self):
        """When channels are identical, no exception is raised."""
        expected = "UCabc123"
        authenticated = "UCabc123"
        # Should not raise
        assert_expected_channel(
            expected_channel_id=expected, authenticated_channel_id=authenticated
        )

    def test_different_channels_raise_channel_mismatch_error(self):
        """When channels differ, ChannelMismatchError is raised."""
        expected = "UCabc123"
        authenticated = "UCdef456"

        with pytest.raises(ChannelMismatchError) as exc_info:
            assert_expected_channel(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
            )

        # Verify both IDs are in the error message
        error_msg = str(exc_info.value)
        assert expected in error_msg
        assert authenticated in error_msg

    def test_channel_comparison_is_case_sensitive(self):
        """Channel comparison is case-sensitive (exact match required)."""
        expected = "UCabc123"
        authenticated = "ucabc123"  # lowercase

        with pytest.raises(ChannelMismatchError):
            assert_expected_channel(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
            )

    def test_empty_expected_channel_id_raises_value_error(self):
        """Empty expected_channel_id raises ValueError (fail-closed)."""
        expected = ""
        authenticated = "UCabc123"

        with pytest.raises(ValueError) as exc_info:
            assert_expected_channel(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
            )

        assert "expected_channel_id must not be empty" in str(exc_info.value)

    def test_empty_authenticated_channel_id_raises_value_error(self):
        """Empty authenticated_channel_id raises ValueError (fail-closed)."""
        expected = "UCabc123"
        authenticated = ""

        with pytest.raises(ValueError) as exc_info:
            assert_expected_channel(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
            )

        assert "authenticated_channel_id must not be empty" in str(exc_info.value)

    def test_both_channels_empty_raises_value_error(self):
        """Empty expected_channel_id is checked first, raises ValueError."""
        expected = ""
        authenticated = ""

        with pytest.raises(ValueError) as exc_info:
            assert_expected_channel(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
            )

        assert "expected_channel_id must not be empty" in str(exc_info.value)


class TestAssertExpectedChannelForIntent:
    """Tests for assert_expected_channel_for_intent function."""

    def test_all_three_matching_channels_do_not_raise(self):
        """When all three channels match, no exception is raised."""
        channel_id = "UCabc123"

        # Should not raise
        assert_expected_channel_for_intent(
            expected_channel_id=channel_id,
            authenticated_channel_id=channel_id,
            intent_channel_id=channel_id,
        )

    def test_intent_channel_diverges_raises_channel_mismatch_error(self):
        """
        When intent_channel_id diverges from expected, ChannelMismatchError
        is raised, even if authenticated matches expected.
        """
        expected = "UCabc123"
        authenticated = "UCabc123"  # correct
        intent = "UCdef456"  # diverges

        with pytest.raises(ChannelMismatchError) as exc_info:
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

        error_msg = str(exc_info.value)
        assert "Intent channel mismatch" in error_msg
        assert expected in error_msg
        assert intent in error_msg

    def test_authenticated_channel_diverges_raises_channel_mismatch_error(self):
        """
        When authenticated_channel_id diverges from expected,
        ChannelMismatchError is raised (checked first).
        """
        expected = "UCabc123"
        authenticated = "UCdef456"  # diverges
        intent = "UCabc123"  # correct

        with pytest.raises(ChannelMismatchError) as exc_info:
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

        error_msg = str(exc_info.value)
        assert expected in error_msg
        assert authenticated in error_msg

    def test_both_authenticated_and_intent_diverge_raises_for_authenticated_first(
        self,
    ):
        """
        When both authenticated and intent diverge, the authenticated check
        raises first (assert_expected_channel is called first).
        """
        expected = "UCabc123"
        authenticated = "UCdef456"  # diverges
        intent = "UCghi789"  # also diverges

        with pytest.raises(ChannelMismatchError) as exc_info:
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

        error_msg = str(exc_info.value)
        # The error should be about the authenticated vs expected mismatch
        assert expected in error_msg
        assert authenticated in error_msg

    def test_empty_expected_channel_id_raises_value_error(self):
        """
        Empty expected_channel_id in assert_expected_channel_for_intent
        raises ValueError (checked in first assertion).
        """
        expected = ""
        authenticated = "UCabc123"
        intent = "UCabc123"

        with pytest.raises(ValueError):
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

    def test_empty_authenticated_channel_id_raises_value_error(self):
        """
        Empty authenticated_channel_id in assert_expected_channel_for_intent
        raises ValueError (checked in first assertion).
        """
        expected = "UCabc123"
        authenticated = ""
        intent = "UCabc123"

        with pytest.raises(ValueError):
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

    def test_intent_channel_can_be_validated_separately(self):
        """
        The intent channel validation is separate, so it can fail
        independently of the authenticated validation.
        """
        expected = "UCabc123"
        authenticated = "UCabc123"  # matches
        intent = "UCdef456"  # does not match

        # This should raise for intent mismatch, not authenticated mismatch
        with pytest.raises(ChannelMismatchError) as exc_info:
            assert_expected_channel_for_intent(
                expected_channel_id=expected,
                authenticated_channel_id=authenticated,
                intent_channel_id=intent,
            )

        error_msg = str(exc_info.value)
        assert "Intent channel mismatch" in error_msg
