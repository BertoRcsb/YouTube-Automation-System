import asyncio

import pytest
from google.auth.exceptions import RefreshError, TransportError

from src.infrastructure.youtube import youtube_oauth


class _Creds:
    def __init__(self, failures, error=TransportError):
        self.calls, self.failures, self.error = 0, failures, error

    def refresh(self, _request):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error("boom")


def test_transient_transport_errors_are_retried():
    creds = _Creds(2)
    asyncio.run(youtube_oauth._refresh_with_retry(creds, delays=(0, 0, 0)))
    assert creds.calls == 3


def test_exhausted_retries_raise_the_transport_error():
    creds = _Creds(9)
    with pytest.raises(TransportError):
        asyncio.run(youtube_oauth._refresh_with_retry(creds, delays=(0, 0)))
    assert creds.calls == 3


def test_a_rejected_token_is_never_retried():
    creds = _Creds(9, error=RefreshError)
    with pytest.raises(RefreshError):
        asyncio.run(youtube_oauth._refresh_with_retry(creds, delays=(0, 0, 0)))
    assert creds.calls == 1
