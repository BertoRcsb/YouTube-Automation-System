"""Unit tests for the vidIQ client lifecycle context manager."""

import pytest

from src.infrastructure.vidiq.lifecycle import open_vidiq_client


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def connect(self) -> None:
        self.calls.append("connect")

    async def close(self) -> None:
        self.calls.append("close")


class ExplodingConnectClient(FakeClient):
    async def connect(self) -> None:
        await super().connect()
        raise RuntimeError("connect failed")


async def test_connect_called_before_yield_and_close_on_normal_exit():
    client = FakeClient()
    async with open_vidiq_client(client) as yielded:
        assert yielded is client
        assert client.calls == ["connect"]
    assert client.calls == ["connect", "close"]


async def test_close_called_when_body_raises():
    client = FakeClient()
    with pytest.raises(ValueError, match="boom"):
        async with open_vidiq_client(client):
            raise ValueError("boom")
    assert client.calls == ["connect", "close"]


async def test_close_not_called_when_connect_fails():
    client = ExplodingConnectClient()
    with pytest.raises(RuntimeError, match="connect failed"):
        async with open_vidiq_client(client):
            pytest.fail("body should not run when connect fails")
    assert client.calls == ["connect"]
