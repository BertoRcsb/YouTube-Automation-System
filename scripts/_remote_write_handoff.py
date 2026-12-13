"""Fail-closed entrypoint for legacy scripts that used direct YouTube writes.

Historical scripts remain readable for audit, but their old write paths must
not run independently of the session OrderLedger and PublicationGateway.
"""

from __future__ import annotations

import sys


def refuse(script_name: str, *, supported: str | None = None) -> "NoReturn":
    message = (
        f"{script_name}: direct YouTube writes are disabled. "
        "Rebuild the operation as a current reviewed package and route it "
        "through a command backed by PublicationGateway/OrderLedger."
    )
    if supported is None:
        message += " This operation is not represented by the current Gateway; handoff required."
    else:
        message += f" Supported operation: {supported}."
    print(message, file=sys.stderr)
    raise SystemExit(2)

