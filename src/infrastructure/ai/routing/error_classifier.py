"""Classify LLM provider exceptions into retry categories."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.application.services.retry_policy import RetryCategory

if TYPE_CHECKING:
    pass

# Tolerant SDK imports
_anthropic_module = None
_openai_module = None
_google_api_core_module = None

try:
    import anthropic as _anthropic_module
except ImportError:
    _anthropic_module = None

try:
    import openai as _openai_module
except ImportError:
    _openai_module = None

try:
    import google.api_core.exceptions as _google_api_core_module
except ImportError:
    _google_api_core_module = None


@dataclass(frozen=True, slots=True)
class ClassifiedError:
    """Classification of an exception raised by an LLM provider."""

    category: RetryCategory
    retry_after_seconds: float | None
    provider: str | None
    detail: str


def classify(exc: BaseException, *, provider: str | None = None) -> ClassifiedError:
    """
    Classify an exception from an LLM provider into a retry category.

    Args:
        exc: The exception to classify
        provider: Optional provider name for logging

    Returns:
        ClassifiedError with category and optional retry_after seconds
    """
    detail = str(exc)

    # Extract retry_after from HTTP headers if available
    retry_after = _extract_retry_after(exc)

    # Check for rate limit errors (highest priority)
    if _is_rate_limit_error(exc):
        return ClassifiedError(
            category=RetryCategory.RATE_LIMIT,
            retry_after_seconds=retry_after,
            provider=provider,
            detail=detail,
        )

    # Check for transient errors
    if _is_transient_error(exc):
        return ClassifiedError(
            category=RetryCategory.TRANSIENT,
            retry_after_seconds=retry_after,
            provider=provider,
            detail=detail,
        )

    # Check for permanent/auth errors
    if _is_permanent_error(exc):
        return ClassifiedError(
            category=RetryCategory.PERMANENT,
            retry_after_seconds=None,
            provider=provider,
            detail=detail,
        )

    # Check for invalid output
    if _is_invalid_output_error(exc):
        return ClassifiedError(
            category=RetryCategory.INVALID_OUTPUT,
            retry_after_seconds=None,
            provider=provider,
            detail=detail,
        )

    # Default to provider error
    return ClassifiedError(
        category=RetryCategory.PROVIDER_ERROR,
        retry_after_seconds=retry_after,
        provider=provider,
        detail=detail,
    )


def _extract_retry_after(exc: BaseException) -> float | None:
    """
    Extract retry_after_seconds from exception attributes or headers.

    Checks:
    - exc.retry_after attribute (Anthropic, OpenAI)
    - exc.response.headers['retry-after'] (HTTP responses)
    """
    # Try direct attribute first
    if hasattr(exc, "retry_after"):
        retry_after = getattr(exc, "retry_after", None)
        if retry_after is not None:
            try:
                return float(retry_after)
            except (TypeError, ValueError):
                pass

    # Try response headers
    if hasattr(exc, "response"):
        response = exc.response
        if hasattr(response, "headers"):
            retry_after_header = response.headers.get("retry-after")
            if retry_after_header:
                try:
                    return float(retry_after_header)
                except (TypeError, ValueError):
                    pass

    return None


def _is_rate_limit_error(exc: BaseException) -> bool:
    """Check if exception is a rate limit error."""
    exc_type_name = type(exc).__name__
    exc_module = type(exc).__module__

    # Anthropic rate limit
    if _anthropic_module is not None:
        if isinstance(exc, _anthropic_module.RateLimitError):
            return True

    # OpenAI rate limit
    if _openai_module is not None:
        if isinstance(exc, _openai_module.RateLimitError):
            return True

    # Google rate limit
    if _google_api_core_module is not None:
        if isinstance(exc, _google_api_core_module.ResourceExhausted):
            return True

    # HTTP 429 by status code
    if hasattr(exc, "status_code") and exc.status_code == 429:
        return True
    if hasattr(exc, "resp") and hasattr(exc.resp, "status") and exc.resp.status == 429:
        return True

    return False


def _is_transient_error(exc: BaseException) -> bool:
    """Check if exception is a transient error."""
    exc_type_name = type(exc).__name__

    # Timeouts
    if isinstance(exc, TimeoutError):
        return True
    if exc_type_name == "TimeoutError":
        return True
    if exc_type_name == "asyncio.TimeoutError":
        return True

    try:
        import asyncio
        if isinstance(exc, asyncio.TimeoutError):
            return True
    except (ImportError, AttributeError):
        pass

    # Anthropic transient errors
    if _anthropic_module is not None:
        if isinstance(exc, _anthropic_module.APIStatusError):
            if hasattr(exc, "status_code") and exc.status_code >= 500:
                return True
        # APIConnectionError is typically transient
        if isinstance(exc, _anthropic_module.APIConnectionError):
            return True

    # OpenAI transient errors
    if _openai_module is not None:
        if isinstance(exc, _openai_module.APIStatusError):
            if hasattr(exc, "status_code") and exc.status_code >= 500:
                return True
        if isinstance(exc, _openai_module.APIConnectionError):
            return True

    # Google transient errors
    if _google_api_core_module is not None:
        if isinstance(exc, _google_api_core_module.ServiceUnavailable):
            return True
        if isinstance(exc, _google_api_core_module.DeadlineExceeded):
            return True

    # HTTP 5xx by status code
    if hasattr(exc, "status_code"):
        if 500 <= exc.status_code < 600:
            return True
    if hasattr(exc, "resp") and hasattr(exc.resp, "status"):
        if 500 <= exc.resp.status < 600:
            return True

    return False


def _is_permanent_error(exc: BaseException) -> bool:
    """Check if exception is a permanent/auth error."""
    # Anthropic auth errors
    if _anthropic_module is not None:
        if isinstance(exc, _anthropic_module.AuthenticationError):
            return True

    # OpenAI auth errors
    if _openai_module is not None:
        if isinstance(exc, _openai_module.AuthenticationError):
            return True

    # Google auth errors
    if _google_api_core_module is not None:
        if isinstance(exc, _google_api_core_module.PermissionDenied):
            return True

    # HTTP 401/403 by status code
    if hasattr(exc, "status_code"):
        if exc.status_code in (401, 403):
            return True
    if hasattr(exc, "resp") and hasattr(exc.resp, "status"):
        if exc.resp.status in (401, 403):
            return True

    return False


def _is_invalid_output_error(exc: BaseException) -> bool:
    """Check if exception is an invalid output error."""
    # JSON decode error
    if isinstance(exc, json.JSONDecodeError):
        return True

    # Pydantic validation error
    try:
        import pydantic
        if isinstance(exc, pydantic.ValidationError):
            return True
    except ImportError:
        pass

    # ValueError during parsing
    if isinstance(exc, ValueError):
        # Be conservative: only classify as INVALID_OUTPUT if the message
        # suggests schema/parsing problems
        msg = str(exc).lower()
        if any(
            keyword in msg
            for keyword in ["schema", "parse", "invalid", "decode", "json", "format"]
        ):
            return True

    return False
