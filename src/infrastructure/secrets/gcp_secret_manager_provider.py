from typing import Any

from google.cloud import secretmanager
import structlog

logger = structlog.get_logger(__name__)


class SecretNotFoundError(Exception):
    """Raised when a secret cannot be found."""

    pass


class GcpSecretManagerProvider:
    """Secret provider using Google Cloud Secret Manager."""

    def __init__(self, project_id: str):
        self.project_id = project_id
        self.client = secretmanager.SecretManagerServiceClient()

    async def get(self, key: str) -> str:
        """Retrieve a secret from GCP Secret Manager."""
        try:
            name = f"projects/{self.project_id}/secrets/{key}/versions/latest"
            response = self.client.access_secret_version(request={"name": name})
            return response.payload.data.decode("UTF-8")
        except Exception as e:
            logger.error("gcp_secret_error", key=key, error=str(e))
            raise SecretNotFoundError(f"Secret '{key}' not found in GCP Secret Manager")

    async def set(self, key: str, value: str) -> None:
        """Store a secret in GCP Secret Manager."""
        try:
            parent = f"projects/{self.project_id}"
            secret: dict[str, Any] = {"replication": {"automatic": {}}}
            response = self.client.create_secret(
                request={"parent": parent, "secret_id": key, "secret": secret}
            )
            version = self.client.add_secret_version(
                request={"parent": response.name, "payload": {"data": value.encode()}}
            )
            logger.info("secret_stored", key=key)
        except Exception as e:
            logger.error("gcp_secret_error", key=key, error=str(e))
            raise

    async def exists(self, key: str) -> bool:
        """Check if secret exists in GCP Secret Manager."""
        try:
            name = f"projects/{self.project_id}/secrets/{key}"
            self.client.get_secret(request={"name": name})
            return True
        except Exception:
            return False
