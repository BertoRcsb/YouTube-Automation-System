import json
import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
import structlog

logger = structlog.get_logger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube",
]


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

            if not credentials.valid:
                if credentials.expired and credentials.refresh_token:
                    credentials.refresh(Request())

            return credentials
        except Exception as e:
            logger.error("oauth_error", error=str(e))
            raise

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
            scopes=SCOPES,
        )

        credentials = flow.run_local_server(port=0)

        await self.secret_provider.set("YT_REFRESH_TOKEN", credentials.refresh_token)
        await self.secret_provider.set("YT_CLIENT_ID", credentials.client_id)
        await self.secret_provider.set("YT_CLIENT_SECRET", credentials.client_secret)

        logger.info("oauth_success", user="authenticated")
