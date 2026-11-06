import keyring
import structlog

logger = structlog.get_logger(__name__)


class SecretNotFoundError(Exception):
    """Raised when a secret cannot be found."""

    pass


class KeyringBackendError(Exception):
    """Raised when keyring backend is insecure (e.g., plaintext fallback)."""

    pass


class KeyringSecretProvider:
    """Secret provider using OS Keyring."""

    SERVICE_NAME = "youtube-automation"

    def __init__(self) -> None:
        """Initialize provider and assert that keyring backend is secure."""
        self._assert_secure_backend()

    def _assert_secure_backend(self) -> None:
        """Assert that keyring is using a secure backend, not plaintext fallback."""
        backend = keyring.get_keyring()
        backend_name = type(backend).__name__
        # List of unsafe fallback backends from keyrings.alt
        unsafe_backends = {
            "PlaintextKeyring",
            "SimpleKeyring",
            "EnvironKeyring",
        }
        if backend_name in unsafe_backends:
            logger.error(
                "keyring_insecure_backend",
                backend=backend_name,
                error="Keyring is using plaintext fallback; secrets would be stored unencrypted",
            )
            raise KeyringBackendError(
                f"Keyring backend '{backend_name}' is insecure (plaintext storage). "
                "This typically occurs in headless environments. "
                "Set SECRET_PROVIDER=gcp or configure a secure keyring backend."
            )
        logger.info("keyring_backend_ok", backend=backend_name)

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
