from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RetryCategory(StrEnum):
    TRANSIENT = "TRANSIENT"
    RATE_LIMIT = "RATE_LIMIT"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    DATA_ERROR = "DATA_ERROR"
    PERMANENT = "PERMANENT"


@dataclass(slots=True)
class RetryDecision:
    should_retry: bool
    backoff_seconds: int = 0
    category: RetryCategory = RetryCategory.TRANSIENT


class RetryPolicy:
    def __init__(self, max_attempts: int = 3):
        self.max_attempts = max_attempts

    def decide(self, category: RetryCategory, attempt: int) -> RetryDecision:
        if category in {RetryCategory.DATA_ERROR, RetryCategory.PERMANENT}:
            return RetryDecision(False, category=category)
        if attempt >= self.max_attempts:
            return RetryDecision(False, category=category)
        if category == RetryCategory.RATE_LIMIT:
            return RetryDecision(True, backoff_seconds=min(60, 2 ** attempt), category=category)
        return RetryDecision(True, backoff_seconds=min(10, attempt * 2), category=category)

