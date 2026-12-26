"""Browserless renewal of the stored vidIQ MCP login (spec 007, RF-02).

Every request goes through ``httpx.MockTransport`` and the secrets live in a
fake provider: nothing here reaches the network or the real keyring.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from urllib.parse import parse_qs

import httpx
import pytest
import structlog

from src.infrastructure.vidiq import oauth
from src.infrastructure.vidiq.oauth import refresh_stored_tokens
from src.infrastructure.vidiq.settings import VidIQSettings
from tests.unit.test_vidiq_integration import FakeSecretProvider

pytestmark = pytest.mark.unit

MCP_URL = "https://mcp.vidiq.com/mcp"
TOKENS_KEY = "vidiq_mcp_oauth_tokens"
CLIENT_INFO_KEY = "vidiq_mcp_client_info"


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    # The renewal lock lives in the system temp dir; keep the tests off the real one.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.delenv("VIDIQ_TOKEN_URL", raising=False)

    def no_network(*args, **kwargs):
        raise AssertionError("a unit test tried to reach the network")

    # Only httpx.MockTransport may answer here.
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)


def _settings(**overrides) -> VidIQSettings:
    return VidIQSettings(mcp_url=MCP_URL, **overrides)


def _token_json(
    *,
    obtained_at: float | None,
    access_token: str = "at-old",
    refresh_token: str | None = "rt-old",
    expires_in: int | None = 1800,
) -> str:
    payload: dict = {"access_token": access_token, "token_type": "Bearer"}
    if expires_in is not None:
        payload["expires_in"] = expires_in
    if refresh_token is not None:
        payload["refresh_token"] = refresh_token
    if obtained_at is not None:
        payload["obtained_at"] = obtained_at
    return json.dumps(payload)


def _secrets(*, with_client_info: bool = True, **token) -> FakeSecretProvider:
    secrets = FakeSecretProvider()
    secrets.data[TOKENS_KEY] = _token_json(**token)
    if with_client_info:
        secrets.data[CLIENT_INFO_KEY] = json.dumps(
            {
                "client_id": "client-abc",
                "redirect_uris": ["http://localhost:8889/integrations/vidiq/oauth/callback"],
            }
        )
    return secrets


def _expired() -> float:
    return time.time() - 3600


class TokenEndpoint:
    """Scripted token endpoint that records every request it receives."""

    def __init__(
        self, status_code: int = 200, body: dict | str | None = None, headers=None, delay=0.0
    ):
        self.requests: list[httpx.Request] = []
        self.status_code = status_code
        self.body = (
            body
            if body is not None
            else {
                "access_token": "at-new",
                "token_type": "Bearer",
                "expires_in": 1800,
                "refresh_token": "rt-new",
            }
        )
        self.headers = headers or {}
        self.delay = delay

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(self.body, str):
            return httpx.Response(self.status_code, text=self.body, headers=self.headers)
        return httpx.Response(self.status_code, json=self.body, headers=self.headers)

    def client(self, **kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), **kwargs)


async def _refresh(secrets, endpoint, *, settings=None, force=False, **client_kwargs) -> str:
    async with endpoint.client(**client_kwargs) as http_client:
        return await refresh_stored_tokens(
            secrets, settings or _settings(), force=force, http_client=http_client
        )


class TestTokenUrlSetting:
    def test_defaults_to_the_token_path_under_the_mcp_url(self):
        assert _settings().token_url == "https://mcp.vidiq.com/mcp/token"
        assert VidIQSettings(mcp_url="https://example.test/mcp/").token_url == (
            "https://example.test/mcp/token"
        )

    def test_environment_variable_overrides_the_default(self, monkeypatch):
        monkeypatch.setenv("VIDIQ_TOKEN_URL", "https://mcp.vidiq.com/oauth/token")
        assert _settings().token_url == "https://mcp.vidiq.com/oauth/token"

    def test_blank_environment_variable_falls_back_to_the_default(self, monkeypatch):
        monkeypatch.setenv("VIDIQ_TOKEN_URL", "  ")
        assert _settings().token_url == "https://mcp.vidiq.com/mcp/token"


class TestWhenToRenew:
    async def test_expired_token_is_renewed_at_the_mcp_token_endpoint(self):
        secrets = _secrets(obtained_at=_expired())
        endpoint = TokenEndpoint()
        before = time.time()

        assert await _refresh(secrets, endpoint) == "REFRESHED"

        assert len(endpoint.requests) == 1
        request = endpoint.requests[0]
        assert request.method == "POST"
        # The SDK would guess https://mcp.vidiq.com/token; vidIQ answers under /mcp.
        assert str(request.url) == "https://mcp.vidiq.com/mcp/token"
        assert request.headers["content-type"] == "application/x-www-form-urlencoded"
        assert parse_qs(request.content.decode()) == {
            "grant_type": ["refresh_token"],
            "refresh_token": ["rt-old"],
            "client_id": ["client-abc"],
            "resource": [MCP_URL],
        }
        stored = json.loads(secrets.data[TOKENS_KEY])
        assert stored["access_token"] == "at-new"
        assert stored["refresh_token"] == "rt-new"
        assert stored["expires_in"] == 1800
        assert before <= stored["obtained_at"] <= time.time()

    async def test_token_without_a_date_is_renewed(self):
        secrets = _secrets(obtained_at=None)
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint) == "REFRESHED"
        assert len(endpoint.requests) == 1

    async def test_token_with_less_than_five_minutes_left_is_renewed(self):
        secrets = _secrets(obtained_at=time.time() - 1800 + 240)
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint) == "REFRESHED"
        assert len(endpoint.requests) == 1

    @pytest.mark.parametrize("seconds_left", [1740, 360], ids=["just-issued", "six-minutes-left"])
    async def test_fresh_token_sends_nothing(self, seconds_left):
        secrets = _secrets(obtained_at=time.time() - 1800 + seconds_left)
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint) == "FRESH"
        assert endpoint.requests == []
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_force_renews_a_token_that_still_looks_fresh(self):
        secrets = _secrets(obtained_at=time.time() - 60)
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint, force=True) == "REFRESHED"
        assert len(endpoint.requests) == 1
        assert json.loads(secrets.data[TOKENS_KEY])["access_token"] == "at-new"

    async def test_answer_without_refresh_token_keeps_the_stored_one(self):
        secrets = _secrets(obtained_at=_expired())
        endpoint = TokenEndpoint(
            body={"access_token": "at-new", "token_type": "Bearer", "expires_in": 1800}
        )
        assert await _refresh(secrets, endpoint) == "REFRESHED"
        stored = json.loads(secrets.data[TOKENS_KEY])
        assert stored["access_token"] == "at-new"
        assert stored["refresh_token"] == "rt-old"

    async def test_without_a_given_client_it_opens_and_closes_its_own(self, monkeypatch):
        secrets = _secrets(obtained_at=_expired())
        endpoint = TokenEndpoint()
        opened = []
        real_client = httpx.AsyncClient

        def client_on_mock_transport(**kwargs):
            client = real_client(transport=httpx.MockTransport(endpoint), **kwargs)
            opened.append((client, kwargs))
            return client

        monkeypatch.setattr(oauth.httpx, "AsyncClient", client_on_mock_transport)

        status = await refresh_stored_tokens(secrets, _settings(request_timeout_seconds=7.0))

        assert status == "REFRESHED"
        assert len(endpoint.requests) == 1
        [(client, kwargs)] = opened
        assert kwargs == {"timeout": 7.0}
        assert client.is_closed


class TestWhenNotToSend:
    @pytest.mark.parametrize(
        "token_url",
        [
            "http://mcp.vidiq.com/mcp/token",
            "https://evil.example/mcp/token",
            "https://mcp.vidiq.com.evil.example/mcp/token",
            "https://mcp.vidiq.com@evil.example/mcp/token",
            "https://mcp.vidiq.com:bad/mcp/token",
            "mcp.vidiq.com/mcp/token",
        ],
    )
    @pytest.mark.parametrize("force", [False, True])
    async def test_token_url_that_is_not_https_on_the_mcp_host_is_refused(self, token_url, force):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint()

        status = await _refresh(
            secrets, endpoint, settings=_settings(token_url=token_url), force=force
        )

        assert status == "FAILED"
        assert endpoint.requests == []
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_stored_token_without_refresh_token(self):
        secrets = _secrets(obtained_at=_expired(), refresh_token=None)
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint) == "NO_REFRESH_TOKEN"
        assert endpoint.requests == []
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_no_stored_token_at_all(self):
        endpoint = TokenEndpoint()
        assert await _refresh(FakeSecretProvider(), endpoint) == "NO_REFRESH_TOKEN"
        assert endpoint.requests == []

    async def test_missing_client_registration_fails_without_a_request(self):
        secrets = _secrets(obtained_at=_expired(), with_client_info=False)
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint()
        assert await _refresh(secrets, endpoint) == "FAILED"
        assert endpoint.requests == []
        assert secrets.data[TOKENS_KEY] == untouched


class TestFailureKeepsTheStoredToken:
    @pytest.mark.parametrize(
        ("status_code", "body"),
        [
            (400, {"error": "invalid_grant"}),
            (401, {"error": "invalid_client"}),
            (500, "upstream exploded"),
            (200, "<html>not a token</html>"),
            (200, {"error": "invalid_grant"}),
            (200, {"access_token": "", "token_type": "Bearer"}),
        ],
    )
    async def test_rejected_or_unreadable_answer(self, status_code, body):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint(status_code=status_code, body=body)

        assert await _refresh(secrets, endpoint) == "FAILED"

        assert len(endpoint.requests) == 1
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_network_error(self):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]

        def unreachable(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route to host", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(unreachable)) as http_client:
            status = await refresh_stored_tokens(secrets, _settings(), http_client=http_client)

        assert status == "FAILED"
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_redirect_is_not_followed(self):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint(
            status_code=307, body="", headers={"location": "https://evil.example/token"}
        )

        # Even a client configured to follow redirects must not carry the refresh token away.
        assert await _refresh(secrets, endpoint, follow_redirects=True) == "FAILED"

        assert [str(request.url) for request in endpoint.requests] == [
            "https://mcp.vidiq.com/mcp/token"
        ]
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_storage_failure_after_the_answer_is_reported_not_raised(self):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]

        async def broken_set(key: str, value: str) -> None:
            raise RuntimeError("keyring locked")

        secrets.set = broken_set
        assert await _refresh(secrets, TokenEndpoint()) == "FAILED"
        assert secrets.data[TOKENS_KEY] == untouched


class TestSecretsStayOutOfTheLogs:
    @pytest.mark.parametrize(
        ("status_code", "body"),
        [
            (200, None),
            (400, {"error": "invalid_grant", "error_description": "body-secret-detail"}),
            (200, "body-secret-detail that is not json"),
        ],
    )
    async def test_no_token_and_no_answer_body_is_logged(self, status_code, body, capsys, caplog):
        secrets = _secrets(obtained_at=_expired())
        endpoint = TokenEndpoint(status_code=status_code, body=body)

        with structlog.testing.capture_logs() as events:
            await _refresh(secrets, endpoint)

        captured = capsys.readouterr()
        logged = json.dumps(events, default=str) + captured.out + captured.err + caplog.text
        for secret in ("at-old", "rt-old", "at-new", "rt-new", "body-secret-detail", "client-abc"):
            assert secret not in logged
        assert events, "the renewal must still leave a trace of what happened"


class TestRenewalLock:
    async def test_two_renewals_at_once_send_a_single_request(self):
        secrets = _secrets(obtained_at=_expired())
        # The delay keeps the first renewal inside the lock while the second arrives.
        endpoint = TokenEndpoint(delay=0.05)

        async with endpoint.client() as http_client:
            statuses = await asyncio.gather(
                refresh_stored_tokens(secrets, _settings(), http_client=http_client),
                refresh_stored_tokens(secrets, _settings(), http_client=http_client),
            )

        assert sorted(statuses) == ["FRESH", "REFRESHED"]
        assert len(endpoint.requests) == 1

    @pytest.mark.parametrize("force", [False, True])
    async def test_waits_for_a_renewal_in_progress_and_reuses_its_token(self, force):
        secrets = _secrets(obtained_at=_expired())
        endpoint = TokenEndpoint()

        async with endpoint.client() as http_client:
            async with oauth._refresh_lock(5.0):
                waiting = asyncio.create_task(
                    refresh_stored_tokens(
                        secrets, _settings(), force=force, http_client=http_client
                    )
                )
                await asyncio.sleep(0.3)
                assert not waiting.done()
                assert endpoint.requests == []
                # The process holding the lock stores its renewed token before releasing it.
                secrets.data[TOKENS_KEY] = _token_json(
                    obtained_at=time.time(), access_token="at-other", refresh_token="rt-other"
                )
            status = await asyncio.wait_for(waiting, timeout=5)

        assert status == "FRESH"
        assert endpoint.requests == []
        assert json.loads(secrets.data[TOKENS_KEY])["access_token"] == "at-other"

    async def test_gives_up_when_the_lock_stays_busy(self):
        secrets = _secrets(obtained_at=_expired())
        untouched = secrets.data[TOKENS_KEY]
        endpoint = TokenEndpoint()

        async with oauth._refresh_lock(5.0):
            status = await _refresh(
                secrets, endpoint, settings=_settings(request_timeout_seconds=0.3)
            )

        assert status == "FAILED"
        assert endpoint.requests == []
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_lock_is_released_after_a_failed_renewal(self):
        secrets = _secrets(obtained_at=_expired())
        assert await _refresh(secrets, TokenEndpoint(status_code=500, body="boom")) == "FAILED"
        # A lock left behind would make this second attempt wait until it gives up.
        assert await asyncio.wait_for(_refresh(secrets, TokenEndpoint()), timeout=2) == "REFRESHED"

    async def test_lock_file_is_created_in_the_temp_dir(self, tmp_path):
        async with oauth._refresh_lock(1.0):
            locks = list(tmp_path.glob("vidiq-mcp-token-refresh*.lock"))
        assert len(locks) == 1

    async def test_lock_held_by_another_process_blocks_the_renewal(self, tmp_path):
        async with oauth._refresh_lock(1.0):
            [lock_file] = tmp_path.glob("vidiq-mcp-token-refresh*.lock")
        holder = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "import sys, time\n"
            "from src.infrastructure.file_locks import locked\n"
            "with open(sys.argv[1], 'a') as handle, locked(handle):\n"
            "    print('locked', flush=True)\n"
            "    time.sleep(30)\n",
            str(lock_file),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            ready = await asyncio.wait_for(holder.stdout.readline(), timeout=15)
            if ready.strip() != b"locked":
                _, stderr = await asyncio.wait_for(holder.communicate(), timeout=5)
                pytest.fail(
                    f"Lock holder failed ({holder.returncode}): {stderr.decode(errors='replace')}"
                )

            secrets = _secrets(obtained_at=_expired())
            untouched = secrets.data[TOKENS_KEY]
            endpoint = TokenEndpoint()

            status = await _refresh(
                secrets, endpoint, settings=_settings(request_timeout_seconds=0.3)
            )

            assert status == "FAILED"
            assert endpoint.requests == []
            assert secrets.data[TOKENS_KEY] == untouched
        finally:
            if holder.returncode is None:
                holder.kill()
            await asyncio.wait_for(holder.wait(), timeout=5)

        # Once the other process is gone the renewal goes through.
        assert await _refresh(secrets, endpoint) == "REFRESHED"
