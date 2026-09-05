"""Lifecycle helpers for vidIQ MCP clients.

Provides an async context manager guaranteeing that a client is connected
before use and always closed afterwards, even when the body raises.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


@asynccontextmanager
async def open_vidiq_client(client: Any) -> AsyncIterator[Any]:
    """Connect ``client``, yield it, and always close it on exit.

    ``close()`` is awaited both on normal exit and when the body raises,
    mirroring the connect/close pattern used by the vidIQ CLI commands.
    """
    await client.connect()
    try:
        yield client
    finally:
        await client.close()
