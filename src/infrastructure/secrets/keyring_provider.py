import keyring
import structlog

logger = structlog.get_logger(__name__)


class SecretNotFoundError(Exception):
    """Raised when a secret cannot be found."""

    pass


class KeyringSecretProvider:
    """Secret provider using OS Keyring."""

    SERVICE_NAME = "youtube-automation"

    async def get(self, key: str) -> str:
        """Retrieve a secret from keyring."""
        try:
            secret = keyring.get_password(self.SERVICE_NAME, key)
            if secret is None:
                logger.error("secret_not_found", key=key)
                raise SecretNotFoundError(f"Secret '{key}' not found in keyring")
            return secret
        except Exception as e:
            logger.error("keyring_error", key=key, error=str(e))
            raise

    async def set(self, key: str, value: str) -> None:
        """Store a secret in keyring."""
        try:
            keyring.set_password(self.SERVICE_NAME, key, value)
            logger.info("secret_stored", key=key)
        except Exception as e:
            logger.error("keyring_error", key=key, error=str(e))
            raise

    async def exists(self, key: str) -> bool:
        """Check if secret exists in keyring."""
        secret = keyring.get_password(self.SERVICE_NAME, key)
        return secret is not None
