from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog

from src.infrastructure.vidiq.models import VidIQTool
from src.infrastructure.vidiq.oauth import (
    OAuthCallbackServer,
    VidIQAuthRequiredError,
    build_oauth_provider,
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


def _find_nested_exception(exc: BaseException, exc_type: type[BaseException]) -> BaseException | None:
    if isinstance(exc, exc_type):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for nested in exc.exceptions:
            found = _find_nested_exception(nested, exc_type)
            if found is not None:
                return found
    return None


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

    async def connect(self) -> None:
        if self._session is not None:
            return
        if ClientSession is None or streamable_http_client is None:
            raise VidIQMcpDependencyError(f"MCP SDK unavailable: {MCP_IMPORT_ERROR}")

        oauth = build_oauth_provider(
            self._secret_provider,
            self.settings,
            interactive=self._interactive,
            callback_server=self._callback_server,
            on_authorization_url=self._on_authorization_url,
        )
        http_client = create_mcp_http_client(
            auth=oauth,
            timeout=httpx.Timeout(self.settings.request_timeout_seconds, read=self.settings.request_timeout_seconds),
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
                raise VidIQMcpError(f"MCP HTTP error: {http_exc.response.status_code}") from http_exc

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
        session = self._require_session()
        response = await session.list_tools()
        self._tools = [
            VidIQTool(
                name=tool.name,
                description=getattr(tool, "description", None),
                input_schema=getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None),
            )
            for tool in response.tools
        ]
        self._capabilities = VidIQCapabilities.from_tools(self._tools)
        logger.info("vidiq_tools_discovered", count=len(self._tools), tools=[t.name for t in self._tools])
        return self._tools

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> ParsedToolResult:
        session = self._require_session()
        result = await session.call_tool(name, arguments=arguments or {})
        return parse_tool_result(name, result)

    async def call_capability(self, capability: str, arguments: dict[str, Any] | None = None) -> ParsedToolResult:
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
