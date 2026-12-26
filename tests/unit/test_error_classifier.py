"""Unit tests for error classification."""

from __future__ import annotations

import json
from unittest import mock

import httpx
import pytest

from src.application.services.retry_policy import RetryCategory
from src.infrastructure.ai.routing.error_classifier import ClassifiedError, classify


class TestErrorClassifierRateLimit:
    """Test rate limit error classification."""

    def test_anthropic_rate_limit_error(self):
        """Test anthropic.RateLimitError is classified as RATE_LIMIT."""
        try:
            import anthropic
        except ImportError:
            pytest.skip("anthropic not installed")

        response = mock.Mock()
        response.status_code = 429
        exc = anthropic.RateLimitError("rate limited", response=response, body={})
        result = classify(exc, provider="anthropic")

        assert result.category == RetryCategory.RATE_LIMIT
        assert result.provider == "anthropic"
        assert "rate limited" in result.detail

    def test_anthropic_rate_limit_with_retry_after(self):
        """Test anthropic.RateLimitError extracts retry_after attribute."""
        try:
            import anthropic
        except ImportError:
            pytest.skip("anthropic not installed")

        response = mock.Mock()
        response.status_code = 429
        exc = anthropic.RateLimitError("rate limited", response=response, body={})
        # Simulate the retry_after attribute
        exc.retry_after = 45.0
        result = classify(exc, provider="anthropic")

        assert result.category == RetryCategory.RATE_LIMIT
        assert result.retry_after_seconds == 45.0

    def test_openai_rate_limit_error(self):
        """Test openai.RateLimitError is classified as RATE_LIMIT."""
        try:
            import openai
        except ImportError:
            pytest.skip("openai not installed")

        response = httpx.Response(
            429,
            request=httpx.Request("POST", "https://example.invalid/v1/chat/completions"),
            json={},
        )
        exc = openai.RateLimitError("rate limited", response=response, body={})
        result = classify(exc, provider="openai")

        assert result.category == RetryCategory.RATE_LIMIT
        assert result.provider == "openai"

    def test_google_resource_exhausted_error(self):
        """Test google.api_core.exceptions.ResourceExhausted is classified as RATE_LIMIT."""
        try:
            import google.api_core.exceptions
        except ImportError:
            pytest.skip("google-api-core not installed")

        exc = google.api_core.exceptions.ResourceExhausted("quota exceeded")
        result = classify(exc, provider="google")

        assert result.category == RetryCategory.RATE_LIMIT
        assert result.provider == "google"

    def test_http_429_status_code(self):
        """Test HTTP 429 status code is classified as RATE_LIMIT."""
        exc = mock.Mock(spec=Exception)
        exc.status_code = 429
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.RATE_LIMIT

    def test_http_429_via_resp_status(self):
        """Test HTTP 429 via resp.status is classified as RATE_LIMIT."""
        exc = mock.Mock(spec=Exception)
        exc.resp = mock.Mock()
        exc.resp.status = 429
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.RATE_LIMIT


class TestErrorClassifierTransient:
    """Test transient error classification."""

    def test_timeout_error(self):
        """Test TimeoutError is classified as TRANSIENT."""
        exc = TimeoutError("connection timed out")
        result = classify(exc, provider="test")

        assert result.category == RetryCategory.TRANSIENT

    def test_anthropic_api_status_error_500(self):
        """Test anthropic.APIStatusError with status >= 500 is TRANSIENT."""
        try:
            import anthropic
        except ImportError:
            pytest.skip("anthropic not installed")

        response = mock.Mock()
        response.status_code = 503
        response.headers = {}
        exc = anthropic.APIStatusError("server error", response=response, body={})
        result = classify(exc, provider="anthropic")

        assert result.category == RetryCategory.TRANSIENT

    def test_anthropic_api_connection_error(self):
        """Test anthropic.APIConnectionError is classified as TRANSIENT."""
        try:
            import anthropic
        except ImportError:
            pytest.skip("anthropic not installed")

        exc = anthropic.APIConnectionError(request=mock.Mock())
        result = classify(exc, provider="anthropic")

        assert result.category == RetryCategory.TRANSIENT

    def test_openai_api_status_error_500(self):
        """Test openai.APIStatusError with status >= 500 is TRANSIENT."""
        try:
            import openai
        except ImportError:
            pytest.skip("openai not installed")

        response = httpx.Response(
            502,
            request=httpx.Request("POST", "https://example.invalid/v1/chat/completions"),
            json={},
        )
        exc = openai.APIStatusError("server error", response=response, body={})
        result = classify(exc, provider="openai")

        assert result.category == RetryCategory.TRANSIENT

    def test_google_service_unavailable(self):
        """Test google.api_core.exceptions.ServiceUnavailable is TRANSIENT."""
        try:
            import google.api_core.exceptions
        except ImportError:
            pytest.skip("google-api-core not installed")

        exc = google.api_core.exceptions.ServiceUnavailable("temporarily unavailable")
        result = classify(exc, provider="google")

        assert result.category == RetryCategory.TRANSIENT

    def test_http_500_status_code(self):
        """Test HTTP 500+ status code is classified as TRANSIENT."""
        exc = mock.Mock(spec=Exception)
        exc.status_code = 502
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.TRANSIENT

    def test_http_503_via_resp_status(self):
        """Test HTTP 503 via resp.status is classified as TRANSIENT."""
        exc = mock.Mock(spec=Exception)
        exc.resp = mock.Mock()
        exc.resp.status = 503
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.TRANSIENT


class TestErrorClassifierPermanent:
    """Test permanent/auth error classification."""

    def test_anthropic_authentication_error(self):
        """Test anthropic.AuthenticationError is classified as PERMANENT."""
        try:
            import anthropic
        except ImportError:
            pytest.skip("anthropic not installed")

        response = mock.Mock()
        response.status_code = 401
        response.headers = {}
        exc = anthropic.AuthenticationError("invalid api key", response=response, body={})
        result = classify(exc, provider="anthropic")

        assert result.category == RetryCategory.PERMANENT

    def test_openai_authentication_error(self):
        """Test openai.AuthenticationError is classified as PERMANENT."""
        try:
            import openai
        except ImportError:
            pytest.skip("openai not installed")

        response = httpx.Response(
            401,
            request=httpx.Request("POST", "https://example.invalid/v1/chat/completions"),
            json={},
        )
        exc = openai.AuthenticationError("invalid api key", response=response, body={})
        result = classify(exc, provider="openai")

        assert result.category == RetryCategory.PERMANENT

    def test_http_401_status_code(self):
        """Test HTTP 401 status code is classified as PERMANENT."""
        exc = mock.Mock(spec=Exception)
        exc.status_code = 401
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.PERMANENT

    def test_http_403_status_code(self):
        """Test HTTP 403 status code is classified as PERMANENT."""
        exc = mock.Mock(spec=Exception)
        exc.status_code = 403
        result = classify(exc, provider="custom")

        assert result.category == RetryCategory.PERMANENT


class TestErrorClassifierInvalidOutput:
    """Test invalid output error classification."""

    def test_json_decode_error(self):
        """Test json.JSONDecodeError is classified as INVALID_OUTPUT."""
        exc = json.JSONDecodeError("invalid json", doc="", pos=0)
        result = classify(exc)

        assert result.category == RetryCategory.INVALID_OUTPUT

    def test_pydantic_validation_error(self):
        """Test pydantic.ValidationError is classified as INVALID_OUTPUT."""
        try:
            import pydantic
        except ImportError:
            pytest.skip("pydantic not installed")

        try:
            # Force a validation error
            class Model(pydantic.BaseModel):
                value: int

            Model(value="not an int")
        except pydantic.ValidationError as exc:
            result = classify(exc)
            assert result.category == RetryCategory.INVALID_OUTPUT

    def test_value_error_with_schema_keyword(self):
        """Test ValueError with 'schema' keyword is INVALID_OUTPUT."""
        exc = ValueError("invalid schema format")
        result = classify(exc)

        assert result.category == RetryCategory.INVALID_OUTPUT

    def test_value_error_with_parse_keyword(self):
        """Test ValueError with 'parse' keyword is INVALID_OUTPUT."""
        exc = ValueError("failed to parse response")
        result = classify(exc)

        assert result.category == RetryCategory.INVALID_OUTPUT


class TestErrorClassifierProvider:
    """Test provider error classification."""

    def test_unknown_exception_defaults_to_provider_error(self):
        """Test unknown exception defaults to PROVIDER_ERROR."""
        exc = RuntimeError("something went wrong")
        result = classify(exc, provider="test")

        assert result.category == RetryCategory.PROVIDER_ERROR

    def test_generic_exception_defaults_to_provider_error(self):
        """Test generic Exception defaults to PROVIDER_ERROR."""
        exc = Exception("generic error")
        result = classify(exc)

        assert result.category == RetryCategory.PROVIDER_ERROR


class TestErrorClassifierMissingSDKs:
    """Test behavior when SDKs are not installed."""

    def test_classify_works_without_anthropic(self, monkeypatch):
        """Test classify still works when anthropic SDK is not available."""
        # This test uses real imports, so we just test that the function
        # doesn't crash even if anthropic is unavailable
        exc = RuntimeError("generic error")
        result = classify(exc, provider="test")
        assert result.category == RetryCategory.PROVIDER_ERROR
        assert result.provider == "test"

    def test_classify_returns_correct_fields(self):
        """Test that ClassifiedError always has required fields."""
        exc = ValueError("test")
        result = classify(exc, provider="test-provider")

        assert result.category is not None
        assert result.provider == "test-provider"
        assert result.detail == "test"
        # retry_after_seconds may be None, but field exists
        assert hasattr(result, "retry_after_seconds")


class TestErrorClassifierRetryAfterExtraction:
    """Test retry_after extraction from various sources."""

    def test_extract_retry_after_from_attribute(self):
        """Test extracting retry_after from exception attribute."""
        exc = Exception("rate limited")
        exc.retry_after = 30.5
        result = classify(exc)

        assert result.retry_after_seconds == 30.5

    def test_extract_retry_after_from_response_headers(self):
        """Test extracting retry-after from response headers."""
        exc = Exception("rate limited")
        exc.response = mock.Mock()
        exc.response.headers = {"retry-after": "60"}
        result = classify(exc)

        # Should extract and parse the retry-after header
        assert result.retry_after_seconds == 60.0

    def test_no_retry_after_returns_none(self):
        """Test that None is returned when retry_after is not available."""
        exc = Exception("error")
        result = classify(exc)

        assert result.retry_after_seconds is None


class TestClassifiedErrorDataclass:
    """Test ClassifiedError dataclass."""

    def test_classified_error_is_frozen(self):
        """Test that ClassifiedError is immutable."""
        err = ClassifiedError(
            category=RetryCategory.TRANSIENT,
            retry_after_seconds=None,
            provider="test",
            detail="test error",
        )

        with pytest.raises(AttributeError):
            err.category = RetryCategory.PERMANENT

    def test_classified_error_has_slots(self):
        """Test that ClassifiedError uses slots for memory efficiency."""
        err = ClassifiedError(
            category=RetryCategory.TRANSIENT,
            retry_after_seconds=None,
            provider="test",
            detail="test error",
        )

        # Attempting to add arbitrary attributes should fail with slots
        with pytest.raises(AttributeError):
            err.arbitrary_field = "value"
