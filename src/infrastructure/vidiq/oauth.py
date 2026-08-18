from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import parse_qs, urlparse

import structlog

from src.application.ports.secret_provider import SecretProvider
from src.infrastructure.vidiq.settings import VidIQSettings
from src.infrastructure.vidiq.token_storage import SecretProviderMcpTokenStorage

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

            await self._respond(writer, 200, "vidIQ authorization received. You can close this tab.")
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
            "Connection: close\r\n\r\n".encode() + payload
        )
        await writer.drain()


def build_oauth_provider(
    secret_provider: SecretProvider,
    settings: VidIQSettings,
    *,
    interactive: bool = False,
    callback_server: OAuthCallbackServer | None = None,
    on_authorization_url=None,
):
    """Build the SDK OAuthClientProvider for the vidIQ MCP server.

    Non-interactive contexts (worker, doctor) refuse to open a browser
    flow and raise VidIQAuthRequiredError so callers can report
    AUTH_REQUIRED instead of hanging.
    """
    if OAuthClientProvider is None:
        raise RuntimeError(f"MCP SDK unavailable: {_MCP_IMPORT_ERROR}")

    storage = SecretProviderMcpTokenStorage(secret_provider)

    async def redirect_handler(authorization_url: str) -> None:
        if not interactive:
            raise VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")
        if on_authorization_url is not None:
            result = on_authorization_url(authorization_url)
            if asyncio.iscoroutine(result):
                await result
        else:  # pragma: no cover - default operator hint
            logger.info("vidiq_oauth_authorization_url", url=authorization_url)

    async def callback_handler() -> tuple[str, str | None]:
        if not interactive or callback_server is None:
            raise VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED")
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
