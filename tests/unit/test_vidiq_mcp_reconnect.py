"""Session renewal in ``VidIQMcpClient`` (spec 007, RF-02).

The SDK transport and session are replaced by fakes; the last class drives the
real SDK over ``httpx.MockTransport`` to pin down what a rejected token really
looks like. Nothing here reaches the network or the real keyring.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from src.infrastructure.vidiq import mcp_client, oauth
from src.infrastructure.vidiq.mcp_client import VidIQMcpClient, VidIQMcpError
from src.infrastructure.vidiq.oauth import VidIQAuthRequiredError
from src.infrastructure.vidiq.settings import VidIQSettings
from tests.unit.test_vidiq_integration import FakeSecretProvider

pytestmark = pytest.mark.unit

MCP_URL = "https://mcp.vidiq.com/mcp"
TOKENS_KEY = "vidiq_mcp_oauth_tokens"
CLIENT_INFO_KEY = "vidiq_mcp_client_info"
BALANCE_CALL = ("tools/call", "vidiq_balance", {})


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    # The renewal lock lives in the system temp dir; keep the tests off the real one.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.delenv("VIDIQ_TOKEN_URL", raising=False)

    def no_network(*args, **kwargs):
        raise AssertionError("a unit test tried to reach the network")

    # Only httpx.MockTransport may answer here.
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)


class FakeVidIQ:
    """Replaces the SDK transport, session, OAuth provider and token renewal.

    ``outcomes`` scripts the session requests in order: a value is returned, an
    exception is raised and a callable is called with this object first.
    """

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.events: list[str] = []
        self.requests: list[tuple] = []
        self.refreshes: list[bool] = []
        self.connections = 0
        self.refresh_error: Exception | None = None
        self.initialize_errors: list[Exception | None] = []
        self.transport_close_error: Exception | None = None
        self.signal_auth_required = None

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(mcp_client, "refresh_stored_tokens", self.refresh_stored_tokens)
        monkeypatch.setattr(mcp_client, "build_oauth_provider", self.build_oauth_provider)
        monkeypatch.setattr(mcp_client, "create_mcp_http_client", lambda **kwargs: object())
        monkeypatch.setattr(mcp_client, "streamable_http_client", self.streamable_http_client)
        monkeypatch.setattr(mcp_client, "ClientSession", self.client_session)

    async def refresh_stored_tokens(self, secret_provider, settings, *, force=False):
        self.events.append("refresh")
        self.refreshes.append(force)
        if self.refresh_error is not None:
            raise self.refresh_error
        return "REFRESHED" if force else "FRESH"

    def build_oauth_provider(self, secret_provider, settings, *, on_auth_required=None, **kwargs):
        self.events.append("provider")
        self.signal_auth_required = on_auth_required
        return object()

    @asynccontextmanager
    async def streamable_http_client(self, url, *, http_client=None):
        self.connections += 1
        self.events.append("transport")
        try:
            yield ("read-stream", "write-stream", lambda: None)
        finally:
            error, self.transport_close_error = self.transport_close_error, None
            if error is not None:
                raise error

    def client_session(self, read_stream, write_stream):
        return _FakeSession(self)

    async def answer(self, request: tuple):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if callable(outcome):
            outcome = outcome(self)
            if asyncio.iscoroutine(outcome):
                outcome = await outcome
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class _FakeSession:
    def __init__(self, vidiq: FakeVidIQ):
        self.vidiq = vidiq

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def initialize(self):
        self.vidiq.events.append("initialize")
        error = self.vidiq.initialize_errors.pop(0) if self.vidiq.initialize_errors else None
        if error is not None:
            raise error

    async def list_tools(self):
        return await self.vidiq.answer(("tools/list",))

    async def call_tool(self, name, arguments=None):
        return await self.vidiq.answer(("tools/call", name, arguments))


def _client(vidiq: FakeVidIQ, monkeypatch) -> VidIQMcpClient:
    vidiq.install(monkeypatch)
    return VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), FakeSecretProvider())


def _balance(value: int = 7) -> SimpleNamespace:
    return SimpleNamespace(structuredContent={"balance": value}, content=[], isError=False)


def _tools(*names: str) -> SimpleNamespace:
    return SimpleNamespace(
        tools=[SimpleNamespace(name=name, description=None, inputSchema=None) for name in names]
    )


def _http_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", MCP_URL)
    return httpx.HTTPStatusError(
        f"HTTP {status_code}",
        request=request,
        response=httpx.Response(status_code, request=request),
    )


def _transport_died_of(vidiq: FakeVidIQ, cause: Exception) -> asyncio.CancelledError:
    """What the caller sees when the SDK transport dies: a bare cancellation.

    The SDK runs each request in the transport's task group, so the real cause
    only shows up when the transport is closed.
    """
    vidiq.transport_close_error = ExceptionGroup("unhandled errors in a TaskGroup", [cause])
    return asyncio.CancelledError()


def _sdk_rejects_the_token(vidiq: FakeVidIQ) -> asyncio.CancelledError:
    # A 401 makes the SDK start the interactive flow, which the provider refuses.
    vidiq.signal_auth_required()
    return _transport_died_of(vidiq, VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED"))


def _auth_signal_but_timeout(vidiq: FakeVidIQ) -> asyncio.CancelledError:
    vidiq.signal_auth_required()
    return _transport_died_of(vidiq, httpx.ReadTimeout("slow"))


async def _sdk_rejects_the_token_while_cancelled_from_outside(vidiq: FakeVidIQ):
    cancelled = _sdk_rejects_the_token(vidiq)
    asyncio.current_task().cancel()
    await asyncio.sleep(0)
    return cancelled  # never reached: the sleep raises the real cancellation


class TestConnect:
    async def test_renews_the_stored_token_before_building_the_oauth_provider(self, monkeypatch):
        vidiq = FakeVidIQ()
        client = _client(vidiq, monkeypatch)

        await client.connect()
        await client.close()

        assert vidiq.events == ["refresh", "provider", "transport", "initialize"]
        assert vidiq.refreshes == [False]

    async def test_failing_renewal_never_breaks_the_connection(self, monkeypatch):
        vidiq = FakeVidIQ(_balance())
        vidiq.refresh_error = RuntimeError("keyring unavailable")
        client = _client(vidiq, monkeypatch)

        await client.connect()
        parsed = await client.call_tool("vidiq_balance")
        await client.close()

        assert parsed.data == {"balance": 7}
        assert vidiq.events == ["refresh", "provider", "transport", "initialize"]

    async def test_already_connected_client_does_not_renew_again(self, monkeypatch):
        vidiq = FakeVidIQ()
        client = _client(vidiq, monkeypatch)

        await client.connect()
        await client.connect()
        await client.close()

        assert vidiq.refreshes == [False]
        assert vidiq.connections == 1


class TestAuthenticationFailureIsRepeatedOnce:
    @pytest.mark.parametrize(
        "failure",
        [
            VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED"),
            _http_error(401),
            ExceptionGroup("unhandled errors in a TaskGroup", [_http_error(401)]),
            _sdk_rejects_the_token,
        ],
        ids=["auth-required", "http-401", "nested-http-401", "sdk-cancels-the-caller"],
    )
    async def test_call_tool_renews_reconnects_and_repeats(self, failure, monkeypatch):
        vidiq = FakeVidIQ(failure, _balance())
        client = _client(vidiq, monkeypatch)

        await client.connect()
        parsed = await client.call_tool("vidiq_balance")
        await client.close()

        assert parsed.data == {"balance": 7}
        assert vidiq.requests == [BALANCE_CALL, BALANCE_CALL]
        assert vidiq.connections == 2
        # The first connection renews only if needed; the retry forces it.
        assert vidiq.refreshes == [False, True]

    @pytest.mark.parametrize(
        "failure",
        [VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED"), _sdk_rejects_the_token],
        ids=["auth-required", "sdk-cancels-the-caller"],
    )
    async def test_list_tools_renews_reconnects_and_repeats(self, failure, monkeypatch):
        vidiq = FakeVidIQ(failure, _tools("vidiq_balance", "vidiq_video_watch"))
        client = _client(vidiq, monkeypatch)

        await client.connect()
        tools = await client.list_tools()
        await client.close()

        assert [tool.name for tool in tools] == ["vidiq_balance", "vidiq_video_watch"]
        assert client.capabilities().resolve("balance") == "vidiq_balance"
        assert vidiq.requests == [("tools/list",), ("tools/list",)]
        assert vidiq.connections == 2
        assert vidiq.refreshes == [False, True]

    async def test_second_authentication_failure_propagates(self, monkeypatch):
        vidiq = FakeVidIQ(
            VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED"),
            VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED"),
            _balance(),
        )
        client = _client(vidiq, monkeypatch)

        await client.connect()
        with pytest.raises(VidIQAuthRequiredError):
            await client.call_tool("vidiq_balance")
        await client.close()

        assert vidiq.requests == [BALANCE_CALL, BALANCE_CALL]
        assert vidiq.connections == 2
        assert vidiq.refreshes == [False, True]

    async def test_failed_reconnection_reports_auth_required_without_repeating(self, monkeypatch):
        vidiq = FakeVidIQ(_sdk_rejects_the_token, _balance())
        vidiq.initialize_errors = [None, VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")]
        client = _client(vidiq, monkeypatch)

        await client.connect()
        with pytest.raises(VidIQAuthRequiredError):
            await client.call_tool("vidiq_balance")

        assert vidiq.requests == [BALANCE_CALL]
        assert vidiq.refreshes == [False, True]
        with pytest.raises(VidIQMcpError, match="not connected"):
            await client.call_tool("vidiq_balance")


class TestEverythingElseIsNotRepeated:
    @pytest.mark.parametrize(
        "failure",
        [
            httpx.ReadTimeout("slow"),
            TimeoutError("request timed out"),
            _http_error(403),
            _http_error(500),
            RuntimeError("tool exploded"),
            asyncio.CancelledError(),
        ],
        ids=["read-timeout", "timeout", "http-403", "http-500", "runtime-error", "cancelled"],
    )
    async def test_failure_propagates_and_the_session_is_left_alone(self, failure, monkeypatch):
        vidiq = FakeVidIQ(failure, _balance())
        client = _client(vidiq, monkeypatch)

        await client.connect()
        with pytest.raises(type(failure)) as raised:
            await client.call_tool("vidiq_balance")
        assert raised.value is failure
        assert vidiq.requests == [BALANCE_CALL]

        # Same session, no renewal: the next call goes through the open connection.
        parsed = await client.call_tool("vidiq_balance")
        await client.close()

        assert parsed.data == {"balance": 7}
        assert vidiq.connections == 1
        assert vidiq.refreshes == [False]

    async def test_timeout_is_not_repeated_even_when_the_sdk_signalled_auth(self, monkeypatch):
        vidiq = FakeVidIQ(_auth_signal_but_timeout, _balance())
        client = _client(vidiq, monkeypatch)

        await client.connect()
        with pytest.raises(ExceptionGroup) as raised:
            await client.call_tool("vidiq_balance")

        # The paid call may have run on the server: surface the transport's error instead.
        assert isinstance(raised.value.exceptions[0], httpx.ReadTimeout)
        assert vidiq.requests == [BALANCE_CALL]
        assert vidiq.refreshes == [False]

    async def test_cancellation_from_outside_is_never_swallowed(self, monkeypatch):
        vidiq = FakeVidIQ(_sdk_rejects_the_token_while_cancelled_from_outside, _balance())
        client = _client(vidiq, monkeypatch)

        await client.connect()
        call = asyncio.create_task(client.call_tool("vidiq_balance"))
        with pytest.raises(asyncio.CancelledError):
            await call

        assert vidiq.requests == [BALANCE_CALL]
        assert vidiq.refreshes == [False]


class FakeVidIQServer:
    """Minimal MCP server and token endpoint behind ``httpx.MockTransport``."""

    def __init__(self, valid_tokens=()):
        self.valid_tokens = set(valid_tokens)
        self.refresh_token_revoked = False
        self.token_requests: list[httpx.Request] = []
        self.rpc: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/mcp/token":
            self.token_requests.append(request)
            if self.refresh_token_revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.valid_tokens = {"at-new"}
            return httpx.Response(
                200,
                json={
                    "access_token": "at-new",
                    "token_type": "Bearer",
                    "expires_in": 1800,
                    "refresh_token": "rt-new",
                },
            )
        if request.url.path != "/mcp":
            return httpx.Response(404)  # OAuth discovery documents
        if request.method != "POST":
            return httpx.Response(405 if request.method == "GET" else 200)
        message = json.loads(request.content)
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        self.rpc.append((message["method"], bearer))
        if bearer not in self.valid_tokens:
            return httpx.Response(401, headers={"www-authenticate": "Bearer"})
        if "id" not in message:
            return httpx.Response(202)
        return httpx.Response(
            200,
            headers={"mcp-session-id": "session-1"},
            json={"jsonrpc": "2.0", "id": message["id"], "result": self._result(message)},
        )

    @staticmethod
    def _result(message: dict) -> dict:
        if message["method"] == "initialize":
            return {
                "protocolVersion": message["params"]["protocolVersion"],
                "capabilities": {},
                "serverInfo": {"name": "fake-vidiq", "version": "1"},
            }
        if message["method"] == "tools/list":
            return {"tools": [{"name": "vidiq_balance", "inputSchema": {"type": "object"}}]}
        return {"content": [{"type": "text", "text": '{"balance": 7}'}], "isError": False}

    def bearers(self, method: str) -> list[str]:
        return [bearer for seen, bearer in self.rpc if seen == method]


def _stored_login(*, obtained_at: float) -> FakeSecretProvider:
    secrets = FakeSecretProvider()
    secrets.data[TOKENS_KEY] = json.dumps(
        {
            "access_token": "at-old",
            "token_type": "Bearer",
            "expires_in": 1800,
            "refresh_token": "rt-old",
            "obtained_at": obtained_at,
        }
    )
    secrets.data[CLIENT_INFO_KEY] = json.dumps(
        {
            "client_id": "client-abc",
            "redirect_uris": ["http://localhost:8889/integrations/vidiq/oauth/callback"],
        }
    )
    return secrets


def _serve_over_mock_transport(monkeypatch, server: FakeVidIQServer) -> None:
    transport = httpx.MockTransport(server)
    monkeypatch.setattr(
        mcp_client,
        "create_mcp_http_client",
        lambda auth=None, timeout=None: httpx.AsyncClient(
            transport=transport, auth=auth, timeout=timeout, follow_redirects=True
        ),
    )

    async def refresh_over_mock_transport(secret_provider, settings, *, force=False):
        async with httpx.AsyncClient(transport=transport) as http_client:
            return await oauth.refresh_stored_tokens(
                secret_provider, settings, force=force, http_client=http_client
            )

    monkeypatch.setattr(mcp_client, "refresh_stored_tokens", refresh_over_mock_transport)


class TestThroughTheRealSdk:
    async def test_connect_with_an_expired_stored_token_renews_it_first(self, monkeypatch):
        server = FakeVidIQServer()  # the stored at-old is no longer accepted
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time() - 3600)
        client = VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), secrets)

        await client.connect()
        try:
            parsed = await client.call_tool("vidiq_balance")
        finally:
            await client.close()

        assert [(request.method, str(request.url)) for request in server.token_requests] == [
            ("POST", "https://mcp.vidiq.com/mcp/token")
        ]
        assert json.loads(secrets.data[TOKENS_KEY])["access_token"] == "at-new"
        # The new token was already stored when the transport opened.
        assert server.bearers("initialize") == ["at-new"]
        assert parsed.data == {"balance": 7}

    async def test_connect_with_a_token_that_looks_fresh_but_is_refused_renews_it_once(
        self, monkeypatch
    ):
        # A suspended WSL2 keeps a clock that runs behind, so an expired token
        # still looks fresh by its stored date. The server is the judge.
        server = FakeVidIQServer()  # at-old is refused although obtained_at says "now"
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time())
        client = VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), secrets)

        await client.connect()
        try:
            parsed = await client.call_tool("vidiq_balance")
        finally:
            await client.close()

        assert parsed.data == {"balance": 7}
        assert len(server.token_requests) == 1
        assert server.bearers("initialize") == ["at-old", "at-new"]
        assert json.loads(secrets.data[TOKENS_KEY])["refresh_token"] == "rt-new"
        assert asyncio.current_task().cancelling() == 0

    async def test_connect_refused_with_a_dead_refresh_token_asks_for_login_after_one_renewal(
        self, monkeypatch
    ):
        server = FakeVidIQServer()
        server.refresh_token_revoked = True
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time())
        untouched = secrets.data[TOKENS_KEY]
        client = VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), secrets)

        with pytest.raises(VidIQAuthRequiredError):
            await client.connect()

        assert len(server.token_requests) == 1  # one forced renewal, never a loop
        assert server.bearers("initialize") == ["at-old"]
        assert secrets.data[TOKENS_KEY] == untouched

    async def test_token_rejected_mid_session_is_renewed_and_the_call_repeated(self, monkeypatch):
        server = FakeVidIQServer(valid_tokens={"at-old"})
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time())
        client = VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), secrets)

        await client.connect()
        try:
            # A full round trip: the session works with the stored token...
            assert [tool.name for tool in await client.list_tools()] == ["vidiq_balance"]
            assert server.token_requests == []  # fresh by its date: nothing to renew yet
            server.valid_tokens = set()  # ...until it expires on the server.
            parsed = await client.call_tool("vidiq_balance")
        finally:
            await client.close()

        assert parsed.data == {"balance": 7}
        assert len(server.token_requests) == 1
        assert server.bearers("tools/call") == ["at-old", "at-new"]
        assert server.bearers("initialize") == ["at-old", "at-new"]
        assert json.loads(secrets.data[TOKENS_KEY])["refresh_token"] == "rt-new"
        # The transport's own cancellation of this task was fully undone.
        assert asyncio.current_task().cancelling() == 0

    async def test_dead_refresh_token_mid_session_reports_auth_required(self, monkeypatch):
        server = FakeVidIQServer(valid_tokens={"at-old"})
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time())
        untouched = secrets.data[TOKENS_KEY]
        client = VidIQMcpClient(VidIQSettings(mcp_url=MCP_URL), secrets)

        await client.connect()
        try:
            await client.list_tools()
            server.valid_tokens = set()
            server.refresh_token_revoked = True
            # A clean AUTH_REQUIRED, not the transport's bare cancellation.
            with pytest.raises(VidIQAuthRequiredError):
                await client.call_tool("vidiq_balance")
        finally:
            await client.close()

        assert len(server.token_requests) == 1
        assert server.bearers("tools/call") == ["at-old"]
        assert secrets.data[TOKENS_KEY] == untouched
        assert asyncio.current_task().cancelling() == 0

    async def test_refused_token_url_keeps_the_login_and_reports_auth_required(self, monkeypatch):
        server = FakeVidIQServer()
        _serve_over_mock_transport(monkeypatch, server)
        secrets = _stored_login(obtained_at=time.time() - 3600)
        untouched = secrets.data[TOKENS_KEY]
        settings = VidIQSettings(mcp_url=MCP_URL, token_url="http://mcp.vidiq.com/mcp/token")
        client = VidIQMcpClient(settings, secrets)

        with pytest.raises(VidIQAuthRequiredError):
            await client.connect()

        assert server.token_requests == []
        assert secrets.data[TOKENS_KEY] == untouched
