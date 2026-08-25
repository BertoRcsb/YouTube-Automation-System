from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol


@dataclass(slots=True)
class LockToken:
    name: str
    token: str
    run_id: str
    acquired_at: datetime
    expires_at: datetime


class LockManager(Protocol):
    async def acquire(self, name: str, run_id: str, ttl_seconds: int = 300) -> LockToken | None: ...

    async def refresh(self, token: LockToken, ttl_seconds: int = 300) -> LockToken | None: ...

    async def release(self, token: LockToken) -> None: ...


def new_lock_token(name: str, token: str, run_id: str, ttl_seconds: int) -> LockToken:
    now = datetime.now(UTC)
    return LockToken(
        name=name,
        token=token,
        run_id=run_id,
        acquired_at=now,
        expires_at=now + timedelta(seconds=ttl_seconds),
    )

