"""Exclusive advisory file locks that work on Windows, Linux and macOS (spec 016).

POSIX uses ``fcntl.flock``; Windows uses ``msvcrt.locking`` on the first byte of
the lock file. Both lock a dedicated lock file, never the data file itself.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import IO

if sys.platform == "win32":  # pragma: no cover - exercised on the Windows CI job
    import msvcrt

    def _acquire(handle: IO, *, blocking: bool) -> None:
        handle.seek(0)
        mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
        while True:
            try:
                msvcrt.locking(handle.fileno(), mode, 1)
                return
            except OSError:
                if not blocking:
                    raise BlockingIOError("file lock is busy") from None
                # LK_LOCK retries for ~10 s and then raises; keep waiting like flock.
                time.sleep(0.05)

    def _release(handle: IO) -> None:
        handle.seek(0)
        with suppress(OSError):
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _acquire(handle: IO, *, blocking: bool) -> None:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(handle.fileno(), flags)

    def _release(handle: IO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def lock(handle: IO, *, blocking: bool = True) -> None:
    """Take the exclusive lock on an open lock file; non-blocking raises ``BlockingIOError``."""
    _acquire(handle, blocking=blocking)


def unlock(handle: IO) -> None:
    _release(handle)


@contextmanager
def locked(handle: IO) -> Iterator[None]:
    """Hold the exclusive lock on an already open lock file for the block."""
    _acquire(handle, blocking=True)
    try:
        yield
    finally:
        _release(handle)


def user_token() -> str:
    """A per-user suffix for lock files in the shared temp folder."""
    getuid = getattr(os, "getuid", None)
    if getuid is not None:
        return str(getuid())
    return os.environ.get("USERNAME", "user")
