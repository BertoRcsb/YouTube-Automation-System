"""YouTube OAuth authentication and scope configuration.

Default mode is read-only; credentials request minimal scopes for security.

Environment variables:
    YOUTUBE_OAUTH_INCLUDE_ANALYTICS: Set to "1" to include analytics scope (read-only).
                                      Enables access to YouTube Analytics API v2.
    YOUTUBE_OAUTH_MODE: Set to "write" to include write scopes (legacy and force-ssl).
                        Default is read-only mode.
    YOUTUBE_CREDENTIAL_SET: Set to "2", "3", or "4" to use an alternate Google Cloud
                             project's credentials (YT_REFRESH_TOKEN_<N>/YT_CLIENT_ID_<N>/
                             YT_CLIENT_SECRET_<N>), each with its own independent 10,000
                             units/day quota. Use this to keep working once the primary
                             project's daily quota is exhausted.
"""

import os
from pathlib import Path

import structlog
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

logger = structlog.get_logger(__name__)

READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
LEGACY_WRITE_SCOPE = "https://www.googleapis.com/auth/youtube"
WRITE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"


def get_scopes() -> list[str]:
    """Build OAuth scopes from environment flags.

    Default is read-only mode with only READONLY_SCOPE.
    Write mode includes both legacy and force-ssl write scopes.
    """
    scopes = [READONLY_SCOPE]
    if os.getenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS") == "1":
        scopes.append(ANALYTICS_SCOPE)
    if os.getenv("YOUTUBE_OAUTH_MODE") == "write":
        scopes.append(LEGACY_WRITE_SCOPE)
        scopes.append(WRITE_SCOPE)
    return scopes


SCOPES = get_scopes()


def get_credential_suffix() -> str:
    """Keyring key suffix for the credential set selected by the environment.

    Both reading and writing the stored tokens must agree on this, otherwise
    authorizing set 4 silently overwrites set 1's tokens.
    """
    credential_set = os.getenv("YOUTUBE_CREDENTIAL_SET")
    return f"_{credential_set}" if credential_set in ("2", "3", "4") else ""


def _running_under_wsl() -> bool:
    """Detect WSL, where `webbrowser.open()` has no real handler to call."""
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


_TRANSIENT_DELAYS = (2.0, 5.0, 10.0, 20.0)


async def _refresh_with_retry(credentials, delays=_TRANSIENT_DELAYS) -> None:
    """Refresh the token, waiting out transient network failures.

    Only transport errors are retried (DNS, reset, timeout). A rejected token
    (`RefreshError`, e.g. invalid_grant) fails at once: retrying cannot fix it.
    """
    import asyncio

    from google.auth.exceptions import TransportError

    for attempt in range(len(delays) + 1):
        try:
            credentials.refresh(Request())
            return
        except TransportError as exc:
            if attempt == len(delays):
                raise
            logger.warning("oauth_transient_retry", attempt=attempt + 1, error=str(exc)[:120])
            await asyncio.sleep(delays[attempt])


class YouTubeOAuthClient:
    """Handle YouTube OAuth authentication."""

    def __init__(self, secret_provider):
        self.secret_provider = secret_provider

    async def get_authenticated_service(self):
        """Get authenticated YouTube service."""
        try:
            suffix = get_credential_suffix()
            refresh_token = await self.secret_provider.get(f"YT_REFRESH_TOKEN{suffix}")
            client_id = await self.secret_provider.get(f"YT_CLIENT_ID{suffix}")
            client_secret = await self.secret_provider.get(f"YT_CLIENT_SECRET{suffix}")

            credentials = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
            )

            if not credentials.valid and credentials.refresh_token:
                await _refresh_with_retry(credentials)

            return credentials
        except Exception as e:
            logger.error("oauth_error", error=str(e))
            raise RuntimeError(f"OAuth authentication failed: {e}") from e

    async def authenticate_user(self, client_secrets_json: str) -> None:
        """
        Authenticate user with Google OAuth.

        Args:
            client_secrets_json: Path to downloaded client_secret.json from Google Cloud Console
        """
        suffix = get_credential_suffix()

        if suffix:
            # Alternate credential sets live in their own Google Cloud projects,
            # so the client_secret.json on disk (the primary project's) is the
            # wrong client for them. Reuse the client already stored for the set.
            client_id = await self.secret_provider.get(f"YT_CLIENT_ID{suffix}")
            client_secret = await self.secret_provider.get(f"YT_CLIENT_SECRET{suffix}")
            if not client_id or not client_secret:
                raise RuntimeError(
                    f"No client_id/client_secret stored for credential set "
                    f"{os.getenv('YOUTUBE_CREDENTIAL_SET')}; store YT_CLIENT_ID{suffix} "
                    f"and YT_CLIENT_SECRET{suffix} before authorizing it."
                )
            flow = InstalledAppFlow.from_client_config(
                {
                    "installed": {
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                        "token_uri": "https://oauth2.googleapis.com/token",
                    }
                },
                scopes=get_scopes(),
            )
        else:
            if not os.path.exists(client_secrets_json):
                raise FileNotFoundError(f"Client secrets file not found: {client_secrets_json}")

            flow = InstalledAppFlow.from_client_secrets_file(
                client_secrets_json,
                scopes=get_scopes(),
            )

        # In containers, disable browser opening; in host, use default behavior.
        # WSL has no GUI browser handler either -- `webbrowser.open()` calls
        # `xdg-open`, which blocks indefinitely waiting on a D-Bus portal that
        # is never there, so the authorization URL (printed only *after* that
        # call returns) never reaches the operator. Treat it like a container:
        # skip the auto-open and print the URL immediately instead.
        in_container = os.path.exists("/.dockerenv") or _running_under_wsl()

        # Listen on 0.0.0.0 but use localhost for redirect_uri
        credentials = flow.run_local_server(
            host="localhost",
            bind_addr="0.0.0.0",
            # Let the OS choose a free loopback port; fixed ports frequently
            # remain occupied after an interrupted authorization attempt.
            port=0,
            access_type="offline",
            prompt="consent",
            open_browser=not in_container,
        )

        await self.secret_provider.set(f"YT_REFRESH_TOKEN{suffix}", credentials.refresh_token)
        await self.secret_provider.set(f"YT_CLIENT_ID{suffix}", credentials.client_id)
        await self.secret_provider.set(f"YT_CLIENT_SECRET{suffix}", credentials.client_secret)

        logger.info("oauth_success", user="authenticated", credential_set=suffix or "1")
