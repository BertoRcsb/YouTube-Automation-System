from __future__ import annotations

import json
import time
from typing import Any

import structlog

from src.application.ports.secret_provider import SecretProvider
from src.infrastructure.vidiq.settings import (
    OAUTH_CLIENT_INFO_SECRET_KEY,
    OAUTH_TOKENS_SECRET_KEY,
)

OAuthClientInformationFull: Any
OAuthToken: Any

try:
    from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
except Exception:  # pragma: no cover - exercised via dependency error paths
    OAuthClientInformationFull = None
    OAuthToken = None

logger = structlog.get_logger(__name__)


class SecretProviderMcpTokenStorage:
    """MCP ``TokenStorage`` backed by the system ``SecretProvider``.

    OAuth tokens and dynamic client registration data are serialized to
    JSON and stored under dedicated secret keys. Values never touch git,
    logs, the database, or the filesystem.
    """

    def __init__(
        self,
        secret_provider: SecretProvider,
        tokens_key: str = OAUTH_TOKENS_SECRET_KEY,
        client_info_key: str = OAUTH_CLIENT_INFO_SECRET_KEY,
    ):
        self._secrets = secret_provider
        self._tokens_key = tokens_key
        self._client_info_key = client_info_key

    async def get_tokens(self) -> OAuthToken | None:
        raw = await self._read(self._tokens_key)
        if raw is None:
            return None
        try:
            return OAuthToken.model_validate_json(raw)
        except Exception:
            logger.warning("vidiq_oauth_tokens_invalid", key=self._tokens_key)
            return None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        payload = tokens.model_dump(mode="json", exclude_none=True)
        if not payload.get("refresh_token"):
            # A refresh answer may omit the refresh token (RFC 6749 section 6):
            # the one already stored stays valid and must not be lost.
            previous = await self.get_tokens()
            if previous is not None and previous.refresh_token:
                payload["refresh_token"] = previous.refresh_token
        # The SDK reloads tokens without their expiry; this timestamp is what
        # lets token_expires_at() tell an expired session from a fresh one.
        payload["obtained_at"] = time.time()
        await self._secrets.set(self._tokens_key, json.dumps(payload))
        logger.info(
            "vidiq_oauth_tokens_stored", has_refresh_token=bool(payload.get("refresh_token"))
        )

    async def token_expires_at(self) -> float | None:
        """Epoch at which the stored access token expires, or None when unknown.

        Unknown covers no token, no ``expires_in`` and tokens stored before
        ``obtained_at`` existed; callers treat it as already expired.
        """
        raw = await self._read(self._tokens_key)
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            return float(data["obtained_at"]) + float(data["expires_in"])
        except (KeyError, TypeError, ValueError):
            return None

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = await self._read(self._client_info_key)
        if raw is None:
            return None
        try:
            return OAuthClientInformationFull.model_validate_json(raw)
        except Exception:
            logger.warning("vidiq_oauth_client_info_invalid", key=self._client_info_key)
            return None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await self._secrets.set(
            self._client_info_key, client_info.model_dump_json(exclude_none=True)
        )
        logger.info("vidiq_oauth_client_info_stored")

    async def clear(self) -> None:
        """Best-effort removal by overwriting with empty payloads."""
        for key in (self._tokens_key, self._client_info_key):
            try:
                await self._secrets.set(key, "")
            except Exception:
                logger.warning("vidiq_oauth_clear_failed", key=key)

    async def has_tokens(self) -> bool:
        return await self.get_tokens() is not None

    async def _read(self, key: str) -> str | None:
        try:
            if not await self._secrets.exists(key):
                return None
            value = await self._secrets.get(key)
        except Exception:
            return None
        if not value or not value.strip():
            return None
        return value


def parse_stored_tokens(raw: str) -> OAuthToken | None:
    """Parse a serialized token payload (helper for tests/diagnostics)."""
    if not raw or not raw.strip():
        return None
    try:
        return OAuthToken.model_validate_json(raw)
    except Exception:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        try:
            return OAuthToken.model_validate(data)
        except Exception:
            return None
