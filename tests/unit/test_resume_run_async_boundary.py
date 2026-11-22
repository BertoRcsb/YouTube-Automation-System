from __future__ import annotations

import inspect

from src.interfaces.cli import pipeline_commands


def test_gateway_publication_runner_is_synchronous_for_remote_write_api():
    """Gateway methods own asyncio.run(), so their caller must not be a coroutine."""
    assert not inspect.iscoroutinefunction(pipeline_commands._publish_run_via_gateway)

