from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog

from src.infrastructure.vidiq.models import VidIQTool
from src.infrastructure.vidiq.oauth import (
    OAuthCallbackServer,
    VidIQAuthRequiredError,
    build_oauth_provider,
    refresh_stored_tokens,
)
from src.infrastructure.vidiq.result_parser import ParsedToolResult, parse_tool_result
from src.infrastructure.vidiq.settings import VidIQSettings

logger = structlog.get_logger(__name__)

ClientSession: Any
streamable_http_client: Any
create_mcp_http_client: Any
MCP_IMPORT_ERROR: Exception | None

try:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    MCP_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover - dependency wiring is validated in runtime/tests
    ClientSession = None
    streamable_http_client = None
    create_mcp_http_client = None
    MCP_IMPORT_ERROR = exc


class VidIQMcpError(Exception):
    pass


class VidIQMcpAuthError(VidIQMcpError):
    pass


class VidIQMcpCapabilityError(VidIQMcpError):
    pass


class VidIQMcpDependencyError(VidIQMcpError):
    pass


def _find_nested_exception(
    exc: BaseException, exc_type: type[BaseException]
) -> BaseException | None:
    if isinstance(exc, exc_type):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for nested in exc.exceptions:
            found = _find_nested_exception(nested, exc_type)
            if found is not None:
                return found
    return None


def _is_auth_failure(exc: BaseException) -> bool:
    """True for a rejected login: VIDIQ_AUTH_REQUIRED or an HTTP 401, even when nested."""
    if _find_nested_exception(exc, VidIQAuthRequiredError) is not None:
        return True
    http_exc = _find_nested_exception(exc, httpx.HTTPStatusError)
    return isinstance(http_exc, httpx.HTTPStatusError) and http_exc.response.status_code == 401


# Capability -> (exact alias candidates, substring hints). Real availability is
# always decided by the server's list_tools response, never assumed.
CAPABILITY_HINTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "balance": (("vidiq_balance",), ("balance",)),
    "user_channels": (("vidiq_user_channels",), ("user_channel", "my_channel", "channels")),
    "video_watch": (("vidiq_video_watch",), ("video_watch", "watch_video", "watch")),
    "transcript": (("vidiq_video_transcript",), ("transcript",)),
    "keyword_research": (("vidiq_keyword_research",), ("keyword",)),
    "trending_videos": (("vidiq_trending_videos",), ("trending", "trend")),
    "outliers": (("vidiq_outliers",), ("outlier",)),
    "similar_videos": (("vidiq_similar_videos",), ("similar_video",)),
    "similar_thumbnails": (("vidiq_similar_thumbnails",), ("similar_thumbnail",)),
    "analytics": (("vidiq_channel_analytics",), ("analytic",)),
    "youtube_authorization": (
        ("vidiq_authorize_with_youtube",),
        ("authorize_with_youtube", "youtube_authorization"),
    ),
    "job_poll": (("vidiq_job_poll",), ("job_poll", "poll_job", "job_status", "job")),
    "generate_thumbnail": (("vidiq_generate_thumbnail",), ("generate_thumbnail",)),
    "refine_thumbnail": (("vidiq_refine_thumbnail",), ("refine_thumbnail",)),
    "score_thumbnail": (("vidiq_score_thumbnail",), ("score_thumbnail",)),
    "score_title": (("vidiq_score_title",), ("score_title",)),
}


@dataclass(slots=True)
class VidIQCapabilities:
    """Capability matrix resolved from the server's real tool list."""

    tools: dict[str, str | None] = field(default_factory=dict)

    def resolve(self, capability: str) -> str | None:
        return self.tools.get(capability)

    def is_available(self, capability: str) -> bool:
        return self.tools.get(capability) is not None

    def matrix(self) -> dict[str, str]:
        return {
            capability: "AVAILABLE" if tool else "UNAVAILABLE"
            for capability, tool in self.tools.items()
        }

    @classmethod
    def from_tools(cls, tools: list[VidIQTool]) -> VidIQCapabilities:
        names = {tool.name.lower(): tool.name for tool in tools}
        resolved: dict[str, str | None] = {}
        for capability, (aliases, hints) in CAPABILITY_HINTS.items():
            tool_name: str | None = None
            for alias in aliases:
                if alias.lower() in names:
                    tool_name = names[alias.lower()]
                    break
            if tool_name is None:
                for hint in hints:
                    for lower, original in names.items():
                        if hint in lower:
                            tool_name = original
                            break
                    if tool_name is not None:
                        break
            resolved[capability] = tool_name
        return cls(tools=resolved)


class VidIQMcpClient:
    """Streamable-HTTP MCP client for the vidIQ server with SDK OAuth.

    Usage:
        async with VidIQMcpClient(settings, secret_provider) as client:
            tools = await client.list_tools()
            result = await client.call_tool("vidiq_balance")
    """

    def __init__(
        self,
        settings: VidIQSettings,
        secret_provider: Any,
        *,
        interactive: bool = False,
        callback_server: OAuthCallbackServer | None = None,
        on_authorization_url=None,
    ):
        self.settings = settings
        self._secret_provider = secret_provider
        self._interactive = interactive
        self._callback_server = callback_server
        self._on_authorization_url = on_authorization_url
        self._stack: AsyncExitStack | None = None
        self._session: Any = None
        self._tools: list[VidIQTool] = []
        self._capabilities: VidIQCapabilities | None = None
        # Set by the OAuth provider when the SDK asks for a browser login that
        # this client refuses, i.e. when the server rejected the stored token.
        self._auth_required = False

    async def connect(self, *, force_refresh: bool = False) -> None:
        if self._session is not None:
            return
        try:
            await self._connect_once(force_refresh=force_refresh)
        except (VidIQAuthRequiredError, VidIQMcpAuthError):
            # A token the stored date calls fresh can still be refused: the clock
            # of a suspended WSL2 runs behind, or vidIQ revoked it early. Renew by
            # force and try once more. A forced attempt or a browser login is
            # never repeated, so this cannot loop.
            if force_refresh or self._interactive or await self._force_renewal() != "REFRESHED":
                raise
            logger.info("vidiq_mcp_token_refused_on_connect", endpoint=self.settings.mcp_url)
            await self._connect_once(force_refresh=False)

    async def _force_renewal(self) -> str:
        try:
            return await refresh_stored_tokens(self._secret_provider, self.settings, force=True)
        except Exception as exc:
            logger.warning("vidiq_token_refresh_error", error=type(exc).__name__)
            return "FAILED"

    async def _connect_once(self, *, force_refresh: bool) -> None:
        if ClientSession is None or streamable_http_client is None:
            raise VidIQMcpDependencyError(f"MCP SDK unavailable: {MCP_IMPORT_ERROR}")

        # The SDK reloads the stored token without its expiry, sends an expired
        # one as if it were valid and then asks for a browser login. Renewing
        # here, before the provider exists, keeps the login alive unattended.
        try:
            await refresh_stored_tokens(self._secret_provider, self.settings, force=force_refresh)
        except Exception as exc:
            # A failed renewal never blocks the connection: the flow below
            # still reports AUTH_REQUIRED when the login is really gone.
            logger.warning("vidiq_token_refresh_error", error=type(exc).__name__)

        oauth = build_oauth_provider(
            self._secret_provider,
            self.settings,
            interactive=self._interactive,
            callback_server=self._callback_server,
            on_authorization_url=self._on_authorization_url,
            on_auth_required=self._note_auth_required,
        )
        http_client = create_mcp_http_client(
            auth=oauth,
            timeout=httpx.Timeout(
                self.settings.request_timeout_seconds, read=self.settings.request_timeout_seconds
            ),
        )

        stack = AsyncExitStack()
        try:
            read_stream, write_stream, _ = await stack.enter_async_context(
                streamable_http_client(self.settings.mcp_url, http_client=http_client)
            )
            session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()
        except BaseException as exc:
            close_exc: BaseException | None = None
            try:
                await stack.aclose()
            except BaseException as stack_exc:
                close_exc = stack_exc

            auth_exc = _find_nested_exception(exc, VidIQAuthRequiredError)
            if auth_exc is None and close_exc is not None:
                auth_exc = _find_nested_exception(close_exc, VidIQAuthRequiredError)
            if auth_exc is not None:
                raise VidIQAuthRequiredError("VIDIQ_AUTH_REQUIRED") from exc

            http_exc = _find_nested_exception(exc, httpx.HTTPStatusError)
            if http_exc is None and close_exc is not None:
                http_exc = _find_nested_exception(close_exc, httpx.HTTPStatusError)
            if isinstance(http_exc, httpx.HTTPStatusError):
                if http_exc.response.status_code in (401, 403):
                    raise VidIQMcpAuthError("VIDIQ_AUTH_REQUIRED") from http_exc
                raise VidIQMcpError(
                    f"MCP HTTP error: {http_exc.response.status_code}"
                ) from http_exc

            if close_exc is not None:
                raise close_exc from exc
            raise

        self._stack = stack
        self._session = session
        logger.info("vidiq_mcp_connected", endpoint=self.settings.mcp_url)

    async def close(self) -> None:
        if self._stack is not None:
            try:
                await self._stack.aclose()
                # streamable-http closes an async response generator in a
                # scheduled task. Give that task a loop turn before CLI code
                # closes its event loop, otherwise Python reports a destroyed
                # pending task even though the transport was closed.
                await asyncio.sleep(0.05)
            finally:
                self._stack = None
                self._session = None

    async def __aenter__(self) -> VidIQMcpClient:
        await self.connect()
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    async def list_tools(self) -> list[VidIQTool]:
        response = await self._with_auth_retry(lambda session: session.list_tools())
        self._tools = [
            VidIQTool(
                name=tool.name,
                description=getattr(tool, "description", None),
                input_schema=getattr(tool, "inputSchema", None)
                or getattr(tool, "input_schema", None),
            )
            for tool in response.tools
        ]
        self._capabilities = VidIQCapabilities.from_tools(self._tools)
        logger.info(
            "vidiq_tools_discovered", count=len(self._tools), tools=[t.name for t in self._tools]
        )
        return self._tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> ParsedToolResult:
        result = await self._with_auth_retry(
            lambda session: session.call_tool(name, arguments=arguments or {})
        )
        return parse_tool_result(name, result)

    async def call_capability(
        self, capability: str, arguments: dict[str, Any] | None = None
    ) -> ParsedToolResult:
        tool_name = self.capabilities().resolve(capability)
        if tool_name is None:
            raise VidIQMcpCapabilityError(f"{capability.upper()}_UNAVAILABLE")
        return await self.call_tool(tool_name, arguments)

    def capabilities(self) -> VidIQCapabilities:
        if self._capabilities is None:
            return VidIQCapabilities.from_tools(self._tools)
        return self._capabilities

    def discovered_tools(self) -> list[VidIQTool]:
        return list(self._tools)

    def _require_session(self):
        if self._session is None:
            raise VidIQMcpError("Client not connected; call connect() first")
        return self._session

    def _note_auth_required(self) -> None:
        self._auth_required = True

    async def _with_auth_retry(self, request: Callable[[Any], Awaitable[Any]]) -> Any:
        """Run one session request, repeating it once when the login was rejected.

        Only an authentication failure is repeated, after a forced renewal and
        a new connection. A timeout never is: the server may already have run,
        and charged, the call.
        """
        self._auth_required = False
        try:
            return await request(self._require_session())
        except BaseException as exc:
            if not await self._session_lost_to_auth(exc):
                raise
        logger.info("vidiq_mcp_session_expired", endpoint=self.settings.mcp_url)
        await self.connect(force_refresh=True)
        return await request(self._require_session())

    async def _session_lost_to_auth(self, exc: BaseException) -> bool:
        """Close the session and return True when ``exc`` is an authentication failure."""
        if _is_auth_failure(exc):
            with suppress(Exception):
                await self.close()
            return True
        # The SDK transport runs each request in its own task group. When the
        # token is rejected there, this task only sees itself cancelled; the
        # cause shows up when the dead transport is closed.
        if not (self._auth_required and isinstance(exc, asyncio.CancelledError)):
            return False
        try:
            await self.close()
        except Exception as close_exc:
            if not _is_auth_failure(close_exc):
                raise close_exc from exc
        else:
            # Closed cleanly: the cancellation did not come from the transport.
            return False
        task = asyncio.current_task()
        # A cancellation requested from outside is still pending: honour it.
        return task is None or not task.cancelling()
