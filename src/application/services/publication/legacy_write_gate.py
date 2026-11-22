"""Fail-closed handoff for legacy CLI writes without a persisted owner order."""


def reject_legacy_remote_write(operation: str) -> None:
    raise RuntimeError(
        f"Legacy remote {operation} is blocked: this command has no OrderLedger "
        "authorization/readback path. Prepare the exact package and use "
        "live-session order followed by live-session apply/publish."
    )
