"""Track rate-limited providers and manage cooldowns."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(slots=True)
class RateLimitLedger:
    """
    Track which (provider, kind) pairs are rate-limited and manage cooldowns.

    This prevents burning retries on providers that are known to be rate-limited.
    Uses monotonic time (immune to clock adjustments) for deadline tracking.
    """

    _cooldowns: dict[tuple[str, str], float] = field(
        default_factory=dict
    )  # (provider, kind) -> deadline
    _attempt_counts: dict[tuple[str, str], int] = field(
        default_factory=dict
    )  # (provider, kind) -> count
    now: Callable[[], float] = field(default_factory=lambda: time.monotonic)

    def mark_rate_limited(
        self,
        provider: str,
        kind: str,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        """
        Mark a provider+kind as rate-limited with optional explicit retry_after.

        If retry_after_seconds is provided, use it directly. Otherwise, use a
        default backoff schedule: 30s for 1st attempt, 60s for 2nd, 300s for 3rd+.

        Args:
            provider: Provider name (e.g., "anthropic", "openai")
            kind: Request kind/model (e.g., "claude-sonnet", "gpt-4")
            retry_after_seconds: Explicit retry-after from server header/exception, or None
        """
        key = (provider, kind)
        now = self.now()

        if retry_after_seconds is not None:
            # Explicit server-provided retry_after takes precedence
            deadline = now + retry_after_seconds
            self._cooldowns[key] = deadline
        else:
            # Use escalating backoff: 30s -> 60s -> 300s
            attempt_count = self._attempt_counts.get(key, 0) + 1
            self._attempt_counts[key] = attempt_count

            if attempt_count == 1:
                backoff = 30.0
            elif attempt_count == 2:
                backoff = 60.0
            else:
                backoff = 300.0

            deadline = now + backoff
            self._cooldowns[key] = deadline

    def is_available(self, provider: str, kind: str) -> bool:
        """
        Check if a provider+kind is currently available (not in cooldown).

        Returns:
            True if the pair is not rate-limited or cooldown has expired
        """
        key = (provider, kind)
        if key not in self._cooldowns:
            return True

        deadline = self._cooldowns[key]
        now = self.now()
        return now >= deadline

    def cooldown_remaining(self, provider: str, kind: str) -> float:
        """
        Get the remaining cooldown time in seconds.

        Returns:
            0.0 if available, or positive seconds remaining if in cooldown
        """
        key = (provider, kind)
        if key not in self._cooldowns:
            return 0.0

        deadline = self._cooldowns[key]
        now = self.now()
        remaining = deadline - now
        return max(0.0, remaining)

    def clear(self, provider: str, kind: str) -> None:
        """
        Clear rate-limit state after a successful call.

        This resets both the cooldown deadline and the attempt count.

        Args:
            provider: Provider name
            kind: Request kind/model
        """
        key = (provider, kind)
        self._cooldowns.pop(key, None)
        self._attempt_counts.pop(key, None)

    def snapshot(self) -> list[dict]:
        """
        Get a snapshot of currently rate-limited pairs for diagnostics/logging.

        Returns:
            List of dicts with provider, kind, and remaining_seconds for each
            pair currently in cooldown
        """
        now = self.now()
        result = []

        for (provider, kind), deadline in self._cooldowns.items():
            remaining = deadline - now
            if remaining > 0:
                result.append(
                    {
                        "provider": provider,
                        "kind": kind,
                        "remaining_seconds": round(remaining, 1),
                    }
                )

        return result
