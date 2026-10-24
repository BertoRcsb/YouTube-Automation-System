"""YouTube OAuth authentication and scope configuration.

Environment variables:
    YOUTUBE_OAUTH_INCLUDE_ANALYTICS: Set to "1" to include analytics scope (read-only).
                                      Enables access to YouTube Analytics API v2.
    YOUTUBE_OAUTH_MODE: Set to "write" to include write scope (force-ssl).
"""

import os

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
    """Build OAuth scopes from environment flags."""
    scopes = [READONLY_SCOPE, LEGACY_WRITE_SCOPE]
    if os.getenv("YOUTUBE_OAUTH_INCLUDE_ANALYTICS") == "1":
        scopes.append(ANALYTICS_SCOPE)
    if os.getenv("YOUTUBE_OAUTH_MODE") == "write":
        scopes.append(WRITE_SCOPE)
    return scopes


SCOPES = get_scopes()


class YouTubeOAuthClient:
    """Handle YouTube OAuth authentication."""

    def __init__(self, secret_provider):
        self.secret_provider = secret_provider

    async def get_authenticated_service(self):
        """Get authenticated YouTube service."""
        try:
            refresh_token = await self.secret_provider.get("YT_REFRESH_TOKEN")
            client_id = await self.secret_provider.get("YT_CLIENT_ID")
            client_secret = await self.secret_provider.get("YT_CLIENT_SECRET")

            credentials = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
            )

            if not credentials.valid and credentials.refresh_token:
                credentials.refresh(Request())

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
        if not os.path.exists(client_secrets_json):
            raise FileNotFoundError(f"Client secrets file not found: {client_secrets_json}")

        flow = InstalledAppFlow.from_client_secrets_file(
            client_secrets_json,
            scopes=get_scopes(),
        )

        # In containers, disable browser opening; in host, use default behavior
        in_container = os.path.exists("/.dockerenv")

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

        await self.secret_provider.set("YT_REFRESH_TOKEN", credentials.refresh_token)
        await self.secret_provider.set("YT_CLIENT_ID", credentials.client_id)
        await self.secret_provider.set("YT_CLIENT_SECRET", credentials.client_secret)

        logger.info("oauth_success", user="authenticated")
