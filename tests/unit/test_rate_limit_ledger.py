"""Unit tests for rate limit ledger."""

from __future__ import annotations

import pytest

from src.infrastructure.ai.routing.rate_limit_ledger import RateLimitLedger


class TestRateLimitLedgerBasics:
    """Test basic rate limit ledger functionality."""

    def test_newly_available_by_default(self):
        """Test that providers are available by default."""
        ledger = RateLimitLedger()
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_mark_rate_limited_makes_unavailable(self):
        """Test that marking rate limited makes provider unavailable."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)
        assert not ledger.is_available("anthropic", "claude-sonnet")

    def test_cooldown_expires_after_retry_after(self):
        """Test that cooldown expires after the specified retry_after seconds."""
        ledger = RateLimitLedger(now=lambda: 100.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        # At t=100, rate limited with 30s retry_after -> deadline=130
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Advance to t=129 (before deadline)
        ledger.now = lambda: 129.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Advance to t=130 (at deadline)
        ledger.now = lambda: 130.0
        assert ledger.is_available("anthropic", "claude-sonnet")

        # Advance to t=131 (after deadline)
        ledger.now = lambda: 131.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_cooldown_remaining_calculation(self):
        """Test cooldown_remaining returns correct seconds."""
        ledger = RateLimitLedger(now=lambda: 100.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        # At deadline = 130
        ledger.now = lambda: 100.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 30.0

        ledger.now = lambda: 115.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 15.0

        ledger.now = lambda: 130.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 0.0

        ledger.now = lambda: 131.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 0.0


class TestRateLimitLedgerEscalation:
    """Test the escalating backoff when no explicit retry_after."""

    def test_escalation_first_attempt_30s(self):
        """Test first rate limit without explicit retry_after uses 30s backoff."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)

        # Should be unavailable now
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Should still be unavailable at 29s
        ledger.now = lambda: 29.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Should be available at 30s
        ledger.now = lambda: 30.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_escalation_second_attempt_60s(self):
        """Test second rate limit without explicit retry_after uses 60s backoff."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # First rate limit
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Advance past first cooldown and call again
        ledger.now = lambda: 40.0
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)

        # Now deadline should be 40 + 60 = 100
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 99.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 100.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_escalation_third_plus_attempt_300s(self):
        """Test third+ rate limits without explicit retry_after use 300s backoff."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # First rate limit (30s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)
        ledger.now = lambda: 40.0

        # Second rate limit (60s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)
        ledger.now = lambda: 110.0

        # Third rate limit (300s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)

        # Now deadline should be 110 + 300 = 410
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 409.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 410.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_explicit_retry_after_overrides_escalation(self):
        """Test that explicit retry_after overrides escalation backoff."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # First mark with no retry_after (would be 30s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Clear and mark again with explicit retry_after
        ledger.clear("anthropic", "claude-sonnet")
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=90.0)

        # Should use the explicit 90s, not escalation
        ledger.now = lambda: 89.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 90.0
        assert ledger.is_available("anthropic", "claude-sonnet")


class TestRateLimitLedgerClear:
    """Test clearing rate limit state."""

    def test_clear_resets_availability(self):
        """Test that clear() makes provider available again."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=300.0)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.clear("anthropic", "claude-sonnet")
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_clear_resets_attempt_count(self):
        """Test that clear() resets the escalation counter."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # First mark (30s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)
        ledger.now = lambda: 40.0

        # Second mark (60s)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)

        # Clear
        ledger.clear("anthropic", "claude-sonnet")

        # Next mark should be back to 30s (not 300s)
        ledger.now = lambda: 100.0
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=None)

        ledger.now = lambda: 129.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 130.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_clear_nonexistent_provider_is_safe(self):
        """Test that clearing a non-existent provider doesn't raise."""
        ledger = RateLimitLedger()
        # Should not raise
        ledger.clear("nonexistent", "provider")


class TestRateLimitLedgerMultipleProviders:
    """Test tracking multiple providers independently."""

    def test_different_providers_are_independent(self):
        """Test that different providers have independent cooldowns."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # Mark anthropic as rate limited
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # OpenAI should still be available
        assert ledger.is_available("openai", "gpt-4")

    def test_different_kinds_are_independent(self):
        """Test that different kinds of the same provider have independent cooldowns."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # Mark one model as rate limited
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Different model of same provider should be available
        assert ledger.is_available("anthropic", "claude-opus")

    def test_complex_scenario(self):
        """Test a realistic scenario with multiple providers and kinds."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        # Anthropic sonnet gets rate limited
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        # Anthropic opus is available
        assert ledger.is_available("anthropic", "claude-opus")

        # OpenAI is available
        assert ledger.is_available("openai", "gpt-4")

        # Later, try sonnet again but still in cooldown
        ledger.now = lambda: 20.0
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # After cooldown, sonnet is available again
        ledger.now = lambda: 31.0
        assert ledger.is_available("anthropic", "claude-sonnet")


class TestRateLimitLedgerSnapshot:
    """Test snapshot functionality for diagnostics."""

    def test_snapshot_empty_when_no_cooldowns(self):
        """Test that snapshot is empty when no providers are rate limited."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        snapshot = ledger.snapshot()
        assert snapshot == []

    def test_snapshot_includes_active_cooldowns(self):
        """Test that snapshot includes all currently rate-limited pairs."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)
        ledger.mark_rate_limited("openai", "gpt-4", retry_after_seconds=60.0)

        snapshot = ledger.snapshot()
        assert len(snapshot) == 2

        # Both should be in the snapshot
        providers = {item["provider"] for item in snapshot}
        kinds = {item["kind"] for item in snapshot}
        assert "anthropic" in providers
        assert "openai" in providers
        assert "claude-sonnet" in kinds
        assert "gpt-4" in kinds

    def test_snapshot_has_remaining_seconds(self):
        """Test that snapshot includes remaining seconds."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        ledger.now = lambda: 10.0
        snapshot = ledger.snapshot()

        assert len(snapshot) == 1
        item = snapshot[0]
        assert item["remaining_seconds"] == 20.0

    def test_snapshot_excludes_expired_cooldowns(self):
        """Test that snapshot excludes expired cooldowns."""
        ledger = RateLimitLedger(now=lambda: 0.0)

        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        # Advance past cooldown
        ledger.now = lambda: 31.0
        snapshot = ledger.snapshot()

        # Expired cooldown should not appear
        assert snapshot == []

    def test_snapshot_at_exact_deadline(self):
        """Test snapshot behavior at the exact deadline."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)

        ledger.now = lambda: 30.0
        snapshot = ledger.snapshot()

        # At exact deadline, remaining should be 0
        # Actually the cooldown is expired at exact deadline, so snapshot should be empty
        assert snapshot == []


class TestRateLimitLedgerMonotonicTime:
    """Test that ledger uses monotonic time correctly."""

    def test_uses_injected_clock(self):
        """Test that the ledger uses the injected clock function."""
        mock_time = 100.0

        def get_time():
            return mock_time

        ledger = RateLimitLedger(now=get_time)

        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=30.0)
        assert not ledger.is_available("anthropic", "claude-sonnet")

        # Change mock time
        mock_time = 131.0
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_cooldown_remaining_uses_injected_clock(self):
        """Test that cooldown_remaining uses the injected clock."""
        mock_time = 100.0

        def get_time():
            return mock_time

        ledger = RateLimitLedger(now=get_time)

        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=50.0)
        # Deadline = 100 + 50 = 150

        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 50.0

        mock_time = 120.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 30.0

        mock_time = 150.0
        assert ledger.cooldown_remaining("anthropic", "claude-sonnet") == 0.0


class TestRateLimitLedgerMemoryEfficiency:
    """Test that the ledger uses slots for memory efficiency."""

    def test_ledger_has_slots(self):
        """Test that RateLimitLedger uses __slots__."""
        ledger = RateLimitLedger()

        # Should not be able to add arbitrary attributes
        with pytest.raises(AttributeError):
            ledger.arbitrary_field = "value"


class TestRateLimitLedgerZeroRetryAfter:
    """Test edge cases with zero or very small retry_after."""

    def test_zero_retry_after(self):
        """Test that retry_after=0 immediately expires cooldown."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=0.0)

        # Should be available immediately (deadline = 0 + 0 = 0)
        assert ledger.is_available("anthropic", "claude-sonnet")

    def test_very_small_retry_after(self):
        """Test that very small retry_after values work correctly."""
        ledger = RateLimitLedger(now=lambda: 0.0)
        ledger.mark_rate_limited("anthropic", "claude-sonnet", retry_after_seconds=0.1)

        ledger.now = lambda: 0.05
        assert not ledger.is_available("anthropic", "claude-sonnet")

        ledger.now = lambda: 0.1
        assert ledger.is_available("anthropic", "claude-sonnet")
