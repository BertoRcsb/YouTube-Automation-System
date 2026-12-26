from __future__ import annotations

import asyncio
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import structlog

from src.application.ports.secret_provider import SecretProvider
from src.infrastructure import file_locks
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.token_storage import (
    SecretProviderMcpTokenStorage,
    parse_stored_tokens,
)

OAuthClientProvider: Any
OAuthClientMetadata: Any
_MCP_IMPORT_ERROR: Exception | None

try:
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientMetadata

    _MCP_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover - dependency wiring validated at runtime
    OAuthClientProvider = None
    OAuthClientMetadata = None
    _MCP_IMPORT_ERROR = exc

logger = structlog.get_logger(__name__)

# A stored session is renewed this long before its access token expires.
REFRESH_MARGIN_SECONDS = 300.0
_LOCK_POLL_SECONDS = 0.1


class VidIQAuthRequiredError(Exception):
    """Raised when interactive OAuth authorization is required but not allowed."""


class OAuthCallbackServer:
    """One-shot HTTP listener that captures the OAuth authorization callback.

    Runs inside the `api` container on a docker-compose published port so
    the operator's browser (on the host) can complete the redirect.
    """

    def __init__(self, host: str, port: int, path: str):
        self.host = host
        self.port = port
        self.path = path
        self._result: asyncio.Future[tuple[str, str | None]] | None = None
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        self._result = asyncio.get_running_loop().create_future()
        self._server = await asyncio.start_server(self._handle, self.host, self.port)

    async def wait_for_callback(self, timeout: float = 300.0) -> tuple[str, str | None]:
        assert self._result is not None, "server not started"
        return await asyncio.wait_for(self._result, timeout=timeout)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = await reader.readline()
            # Drain headers without inspecting them.
            while True:
                line = await reader.readline()
                if line in (b"\r\n", b"\n", b""):
                    break

            target = request_line.split()[1].decode() if len(request_line.split()) >= 2 else "/"
            parsed = urlparse(target)
            if parsed.path != self.path:
                await self._respond(writer, 404, "Not found")
                return

            params = parse_qs(parsed.query)
            error = params.get("error", [None])[0]
            code = params.get("code", [None])[0]
            state = params.get("state", [None])[0]

            if error or not code:
                await self._respond(writer, 400, f"Authorization failed: {error or 'missing code'}")
                if self._result and not self._result.done():
                    self._result.set_exception(
                        VidIQAuthRequiredError(f"OAuth callback error: {error or 'missing code'}")
                    )
                return

            await self._respond(
                writer, 200, "vidIQ authorization received. You can close this tab."
            )
            if self._result and not self._result.done():
                self._result.set_result((code, state))
        except Exception as exc:  # pragma: no cover - network edge cases
            if self._result and not self._result.done():
                self._result.set_exception(exc)
        finally:
            writer.close()

    @staticmethod
    async def _respond(writer: asyncio.StreamWriter, status: int, body: str) -> None:
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(status, "OK")
        payload = body.encode()
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n".encode()
            + payload
        )
        await writer.drain()


def build_oauth_provider(
    secret_provider: SecretProvider,
    settings: VidIQSettings,
    *,
    interactive: bool = False,
    callback_server: OAuthCallbackServer | None = None,
    on_authorization_url=None,
    on_auth_required: Callable[[], None] | None = None,
):
    """Build the SDK OAuthClientProvider for the vidIQ MCP server.

    Non-interactive contexts (worker, doctor) refuse to open a browser
    flow and raise VidIQAuthRequiredError so callers can report
    AUTH_REQUIRED instead of hanging. ``on_auth_required`` is called just
    before that refusal: the SDK transport hides the exception behind a
    cancellation of its caller, so the client cannot learn it otherwise.
    """
    if OAuthClientProvider is None:
        raise RuntimeError(f"MCP SDK unavailable: {_MCP_IMPORT_ERROR}")

    storage = SecretProviderMcpTokenStorage(secret_provider)

    def auth_required() -> VidIQAuthRequiredError:
        if on_auth_required is not None:
            on_auth_required()
        return VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")

    async def redirect_handler(authorization_url: str) -> None:
        if not interactive:
            raise auth_required()
        if on_authorization_url is not None:
            result = on_authorization_url(authorization_url)
            if asyncio.iscoroutine(result):
                await result
        else:  # pragma: no cover - default operator hint
            logger.info("vidiq_oauth_authorization_url", url=authorization_url)

    async def callback_handler() -> tuple[str, str | None]:
        if not interactive or callback_server is None:
            raise auth_required()
        return await callback_server.wait_for_callback()

    metadata = OAuthClientMetadata.model_validate(
        {
            "client_name": "youtube-automation-system",
            "redirect_uris": [settings.oauth_redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
    )

    return OAuthClientProvider(
        server_url=settings.mcp_url,
        client_metadata=metadata,
        storage=storage,
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )


def _expires_soon(expires_at: float | None) -> bool:
    return expires_at is None or expires_at - time.time() < REFRESH_MARGIN_SECONDS


def _is_trusted_token_url(token_url: str, mcp_url: str) -> bool:
    """The refresh token only ever travels over https to the MCP server's own host."""
    try:
        # Parsed by httpx itself: the host checked here is the host it connects to.
        token, mcp = httpx.URL(token_url), httpx.URL(mcp_url)
    except httpx.InvalidURL:
        return False
    return token.scheme == "https" and bool(token.host) and token.host == mcp.host


@asynccontextmanager
async def _refresh_lock(timeout: float) -> AsyncIterator[None]:
    """Hold the cross-process renewal lock, waiting at most ``timeout`` seconds.

    Two renewals at once would spend the same refresh token twice, and a server
    that rotates refresh tokens rejects the second one.
    """
    path = Path(tempfile.gettempdir()) / f"vidiq-mcp-token-refresh-{file_locks.user_token()}.lock"
    deadline = time.monotonic() + timeout
    with path.open("a") as handle:
        while True:
            try:
                file_locks.lock(handle, blocking=False)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("vidIQ token renewal lock is busy") from None
                # Polled, never blocking: a blocking flock would freeze the event
                # loop and deadlock two renewals running on the same loop.
                await asyncio.sleep(_LOCK_POLL_SECONDS)
        try:
            yield
        finally:
            file_locks.unlock(handle)


async def refresh_stored_tokens(
    secret_provider: SecretProvider,
    settings: VidIQSettings,
    *,
    force: bool = False,
    http_client: httpx.AsyncClient | None = None,
) -> str:
    """Renew the stored vidIQ session with its refresh token, without a browser.

    Returns ``FRESH`` (more than five minutes left, nothing is sent),
    ``REFRESHED``, ``NO_REFRESH_TOKEN`` or ``FAILED``. ``force`` renews even a
    token that still looks fresh. The stored token is only ever replaced by a
    valid answer, and neither tokens nor response bodies are logged.
    """
    storage = SecretProviderMcpTokenStorage(secret_provider)
    seen_expiry = await storage.token_expires_at()
    if not force and not _expires_soon(seen_expiry):
        return "FRESH"
    if not _is_trusted_token_url(settings.token_url, settings.mcp_url):
        logger.warning("vidiq_oauth_refresh_refused", reason="token_url_not_https_on_mcp_host")
        return "FAILED"
    try:
        async with _refresh_lock(settings.request_timeout_seconds):
            expiry = await storage.token_expires_at()
            if expiry != seen_expiry and not _expires_soon(expiry):
                # Another process renewed while this one waited for the lock.
                return "FRESH"
            return await _request_new_tokens(storage, settings, http_client)
    except Exception as exc:
        # Best effort: the caller goes on with the token that is already stored.
        logger.warning("vidiq_oauth_refresh_failed", reason=type(exc).__name__)
        return "FAILED"


async def _request_new_tokens(
    storage: SecretProviderMcpTokenStorage,
    settings: VidIQSettings,
    http_client: httpx.AsyncClient | None,
) -> str:
    tokens = await storage.get_tokens()
    if tokens is None or not tokens.refresh_token:
        return "NO_REFRESH_TOKEN"
    client_info = await storage.get_client_info()
    if client_info is None or not client_info.client_id:
        logger.warning("vidiq_oauth_refresh_failed", reason="client_info_missing")
        return "FAILED"

    form = {
        "grant_type": "refresh_token",
        "refresh_token": tokens.refresh_token,
        "client_id": client_info.client_id,
        "resource": settings.mcp_url,
    }
    client = http_client or httpx.AsyncClient(timeout=settings.request_timeout_seconds)
    try:
        # Never followed: a redirect could carry the refresh token to another host.
        response = await client.post(settings.token_url, data=form, follow_redirects=False)
    finally:
        if http_client is None:
            await client.aclose()

    if response.status_code != 200:
        logger.warning("vidiq_oauth_refresh_failed", status_code=response.status_code)
        return "FAILED"
    renewed = parse_stored_tokens(response.text)
    if renewed is None or not renewed.access_token:
        logger.warning("vidiq_oauth_refresh_failed", reason="invalid_token_response")
        return "FAILED"
    # Stored before anything else: a rotated refresh token that is not saved is lost.
    await storage.set_tokens(renewed)
    logger.info("vidiq_oauth_refreshed")
    return "REFRESHED"
