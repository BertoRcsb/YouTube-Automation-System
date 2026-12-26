"""Write barrier mechanism for Master-only authorization.

Provides a decorator and validation framework to ensure that only code
authorized by the Master can mutate workflow state, memory, or remote resources.

Key components:
- MasterAuthorization: Immutable container for authorization metadata
- require_master_authorization: Decorator that enforces authorization checks
- WriteBarrierViolation: Exception raised when authorization is missing/invalid
- assert_no_unauthorized_write: Audit function to verify decorator application
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from typing import Any, TypeVar


@dataclass(frozen=True)
class MasterAuthorization:
    """Immutable authorization token issued by the Master.

    Represents approval for a specific mutation, tied to a normalized
    OwnerOrder hash and the UTC time the authorization was granted.

    Attributes:
        owner_order_hash: Normalized hash of the OwnerOrder that authorized this action
        granted_at: UTC datetime when the Master granted this authorization
    """

    owner_order_hash: str
    granted_at: datetime


class WriteBarrierViolationError(RuntimeError):
    """Raised when a write operation is attempted without valid Master authorization."""

    pass


# Backwards-compatible public exception alias.
WriteBarrierViolation = WriteBarrierViolationError


F = TypeVar("F", bound=Callable[..., Any])


def require_master_authorization[F: Callable[..., Any]](fn: F) -> F:
    """Decorator that enforces Master authorization for a function.

    The decorated function MUST have a parameter named 'authorization'
    of type MasterAuthorization. This constraint is checked at decoration
    time (fail-fast).

    At call time, if the authorization parameter is missing, None, or not
    a MasterAuthorization instance, WriteBarrierViolation is raised.

    Args:
        fn: The function to decorate. Must have an 'authorization' parameter.

    Returns:
        The decorated function with authorization validation.

    Raises:
        TypeError: If the function does not have an 'authorization' parameter.
    """
    # Fail-fast: check at decoration time that authorization param exists
    sig = inspect.signature(fn)
    if "authorization" not in sig.parameters:
        raise TypeError(
            f"Function {fn.__name__} missing required parameter 'authorization' "
            f"for @require_master_authorization decorator"
        )

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        # Extract authorization from kwargs (most common pattern)
        authorization = kwargs.get("authorization")

        # If not in kwargs, check if it's a positional arg by name
        # (This handles both explicit kwarg and positional arg patterns)
        if authorization is None:
            try:
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                authorization = bound.arguments.get("authorization")
            except TypeError:
                authorization = None

        # Validate authorization
        if authorization is None:
            raise WriteBarrierViolation(
                f"Function {fn.__name__} requires 'authorization' parameter "
                f"of type MasterAuthorization, but received None"
            )

        if not isinstance(authorization, MasterAuthorization):
            raise WriteBarrierViolation(
                f"Function {fn.__name__} requires 'authorization' to be a "
                f"MasterAuthorization instance, but received {type(authorization).__name__}"
            )

        # Authorization valid; proceed
        return fn(*args, **kwargs)

    # Mark the wrapper as protected by write barrier for audit purposes
    wrapper.__wrapped_by_write_barrier__ = True  # type: ignore

    return wrapper  # type: ignore


def assert_no_unauthorized_write(callable_obj: Callable[..., Any]) -> None:
    """Audit function to verify that a callable is protected by write barrier.

    Checks if the given callable has been decorated with @require_master_authorization.
    Raises WriteBarrierViolation if the callable is not properly protected.

    This function is intended for testing/auditing that critical write operations
    are properly gated.

    Args:
        callable_obj: The callable to audit.

    Raises:
        WriteBarrierViolation: If the callable is not decorated with @require_master_authorization.
    """
    if not hasattr(callable_obj, "__wrapped_by_write_barrier__"):
        raise WriteBarrierViolation(
            f"Function {getattr(callable_obj, '__name__', repr(callable_obj))} "
            f"is not protected by @require_master_authorization decorator"
        )
