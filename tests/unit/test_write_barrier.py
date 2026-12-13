"""Tests for the write barrier mechanism.

Covers:
- MasterAuthorization creation and immutability
- @require_master_authorization decorator behavior
- WriteBarrierViolation exception handling
- assert_no_unauthorized_write audit function
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from src.application.services.write_barrier import (
    MasterAuthorization,
    WriteBarrierViolation,
    assert_no_unauthorized_write,
    require_master_authorization,
)


@pytest.mark.unit
class TestMasterAuthorization:
    def test_create_authorization_with_valid_fields(self):
        """MasterAuthorization can be created with hash and datetime."""
        granted_at = datetime.now(timezone.utc)
        auth = MasterAuthorization(
            owner_order_hash="abc123def456",
            granted_at=granted_at
        )
        assert auth.owner_order_hash == "abc123def456"
        assert auth.granted_at == granted_at

    def test_authorization_is_frozen(self):
        """MasterAuthorization is immutable."""
        auth = MasterAuthorization(
            owner_order_hash="abc123def456",
            granted_at=datetime.now(timezone.utc)
        )
        with pytest.raises(AttributeError):
            auth.owner_order_hash = "modified"  # type: ignore


@pytest.mark.unit
class TestRequireMasterAuthorizationDecorator:
    def test_decorator_applied_to_function_with_authorization_param_succeeds(self):
        """Decorator applied at definition time to function with authorization param."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        # Should not raise TypeError
        assert callable(protected_write)

    def test_decorator_fails_fast_if_authorization_param_missing(self):
        """Decorator raises TypeError at definition time if authorization param missing."""
        with pytest.raises(TypeError, match="missing required parameter 'authorization'"):
            @require_master_authorization
            def bad_write(data: str) -> str:
                return f"Wrote: {data}"

    def test_decorated_function_executes_with_valid_authorization_kwarg(self):
        """Decorated function executes normally when called with valid authorization kwarg."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        auth = MasterAuthorization(
            owner_order_hash="order123",
            granted_at=datetime.now(timezone.utc)
        )
        result = protected_write("test_data", authorization=auth)
        assert result == "Wrote: test_data"

    def test_decorated_function_executes_with_valid_authorization_positional(self):
        """Decorated function executes when authorization is passed positionally."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        auth = MasterAuthorization(
            owner_order_hash="order123",
            granted_at=datetime.now(timezone.utc)
        )
        result = protected_write("test_data", auth)
        assert result == "Wrote: test_data"

    def test_decorated_function_raises_violation_if_authorization_is_none(self):
        """Raises WriteBarrierViolation if authorization kwarg is None."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        with pytest.raises(WriteBarrierViolation, match="received None"):
            protected_write("test_data", authorization=None)

    def test_decorated_function_raises_violation_if_authorization_missing(self):
        """Raises WriteBarrierViolation if authorization arg is not provided."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        with pytest.raises((WriteBarrierViolation, TypeError)):
            protected_write("test_data")

    def test_decorated_function_raises_violation_if_authorization_wrong_type(self):
        """Raises WriteBarrierViolation if authorization is wrong type (e.g., string)."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        with pytest.raises(WriteBarrierViolation, match="str"):
            protected_write("test_data", authorization="not_an_auth")  # type: ignore

    def test_decorated_function_raises_violation_if_authorization_is_dict(self):
        """Raises WriteBarrierViolation if authorization is a dict instead of MasterAuthorization."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        with pytest.raises(WriteBarrierViolation, match="dict"):
            protected_write("test_data", authorization={"hash": "abc"})  # type: ignore

    def test_decorated_function_marks_wrapper_with_barrier_attribute(self):
        """Decorated function has __wrapped_by_write_barrier__ attribute."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        assert hasattr(protected_write, '__wrapped_by_write_barrier__')
        assert protected_write.__wrapped_by_write_barrier__ is True

    def test_decorated_function_with_multiple_args_and_authorization(self):
        """Decorator works with functions having multiple arguments."""
        @require_master_authorization
        def complex_write(
            channel_id: str,
            title: str,
            description: str,
            authorization: MasterAuthorization
        ) -> str:
            return f"{channel_id}: {title} - {description}"

        auth = MasterAuthorization(
            owner_order_hash="order456",
            granted_at=datetime.now(timezone.utc)
        )
        result = complex_write(
            "ch123",
            "Test Title",
            "Test Description",
            authorization=auth
        )
        assert result == "ch123: Test Title - Test Description"

    def test_decorated_function_preserves_original_function_name(self):
        """Decorator preserves the original function name via @wraps."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        assert protected_write.__name__ == "protected_write"

    def test_decorated_function_preserves_docstring(self):
        """Decorator preserves the original function docstring via @wraps."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            """Write data to remote storage."""
            return f"Wrote: {data}"

        assert "Write data to remote storage" in (protected_write.__doc__ or "")


@pytest.mark.unit
class TestWriteBarrierViolationException:
    def test_exception_is_runtime_error(self):
        """WriteBarrierViolation is a subclass of RuntimeError."""
        assert issubclass(WriteBarrierViolation, RuntimeError)

    def test_exception_can_be_raised_and_caught(self):
        """WriteBarrierViolation can be raised and caught."""
        with pytest.raises(WriteBarrierViolation):
            raise WriteBarrierViolation("Test violation")


@pytest.mark.unit
class TestAssertNoUnauthorizedWrite:
    def test_assert_passes_for_decorated_function(self):
        """assert_no_unauthorized_write passes for @require_master_authorization decorated function."""
        @require_master_authorization
        def protected_write(data: str, authorization: MasterAuthorization) -> str:
            return f"Wrote: {data}"

        # Should not raise
        assert_no_unauthorized_write(protected_write)

    def test_assert_raises_for_undecorated_function(self):
        """assert_no_unauthorized_write raises for function without @require_master_authorization."""
        def unprotected_write(data: str) -> str:
            return f"Wrote: {data}"

        with pytest.raises(WriteBarrierViolation, match="not protected"):
            assert_no_unauthorized_write(unprotected_write)

    def test_assert_raises_for_regular_function(self):
        """assert_no_unauthorized_write raises for any regular function."""
        def regular_function(x: int) -> int:
            return x * 2

        with pytest.raises(WriteBarrierViolation, match="not protected"):
            assert_no_unauthorized_write(regular_function)

    def test_assert_raises_with_function_name_in_message(self):
        """assert_no_unauthorized_write includes function name in error message."""
        def my_remote_write(data: str) -> str:
            return data

        with pytest.raises(WriteBarrierViolation, match="my_remote_write"):
            assert_no_unauthorized_write(my_remote_write)

    def test_assert_passes_for_lambda_decorated_function(self):
        """assert_no_unauthorized_write passes for decorated lambda (if possible)."""
        # Note: lambdas can't have 'authorization' param by default, but we test
        # that the audit function correctly identifies protected functions
        @require_master_authorization
        def func_with_auth(authorization: MasterAuthorization) -> str:
            return "ok"

        assert_no_unauthorized_write(func_with_auth)


@pytest.mark.unit
class TestIntegrationScenarios:
    def test_end_to_end_authorized_write_succeeds(self):
        """End-to-end: full authorized write flow from authorization to execution."""
        @require_master_authorization
        def publish_short(
            video_id: str,
            title: str,
            authorization: MasterAuthorization
        ) -> str:
            return f"Published {video_id}: {title}"

        # Create authorization from Master
        auth = MasterAuthorization(
            owner_order_hash="live_abc123_hash",
            granted_at=datetime.now(timezone.utc)
        )

        # Execute protected operation
        result = publish_short(
            video_id="dQw4w9WgXcQ",
            title="Best Shorts",
            authorization=auth
        )

        assert result == "Published dQw4w9WgXcQ: Best Shorts"

    def test_end_to_end_unauthorized_write_fails(self):
        """End-to-end: attempting unauthorized write raises violation."""
        @require_master_authorization
        def publish_short(
            video_id: str,
            title: str,
            authorization: MasterAuthorization
        ) -> str:
            return f"Published {video_id}: {title}"

        # Attempt to execute without authorization
        with pytest.raises(WriteBarrierViolation):
            publish_short(
                video_id="dQw4w9WgXcQ",
                title="Best Shorts",
                authorization=None  # type: ignore
            )

    def test_multiple_functions_independently_protected(self):
        """Multiple functions can be independently decorated and verified."""
        @require_master_authorization
        def write_metadata(metadata: dict, authorization: MasterAuthorization) -> str:
            return "metadata written"

        @require_master_authorization
        def write_thumbnail(path: str, authorization: MasterAuthorization) -> str:
            return "thumbnail written"

        def unprotected_helper() -> str:
            return "helper"

        # Both decorated functions should pass audit
        assert_no_unauthorized_write(write_metadata)
        assert_no_unauthorized_write(write_thumbnail)

        # Unprotected function should fail audit
        with pytest.raises(WriteBarrierViolation):
            assert_no_unauthorized_write(unprotected_helper)

    def test_authorization_timestamp_preserved_through_execution(self):
        """Authorization timestamp is preserved and accessible during execution."""
        captured_auth: list[MasterAuthorization] = []

        @require_master_authorization
        def capture_authorization(authorization: MasterAuthorization) -> None:
            captured_auth.append(authorization)

        original_time = datetime(2026, 11, 10, 12, 0, 0, tzinfo=timezone.utc)
        auth = MasterAuthorization(
            owner_order_hash="test_hash",
            granted_at=original_time
        )

        capture_authorization(authorization=auth)

        assert len(captured_auth) == 1
        assert captured_auth[0].granted_at == original_time
        assert captured_auth[0].owner_order_hash == "test_hash"
