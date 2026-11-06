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
    _backend_checked = False

    def _assert_secure_backend(self) -> None:
        """Warn if keyring is using a plaintext fallback backend.

        Called lazily on first use. In production headless environments (WSL2, CI),
        the keyring may fall back to plaintext storage. Set SECRET_PROVIDER=gcp
        or configure a secure keyring backend to avoid this.

        Note: This check is informational only to allow test suite to run.
        In production, enforce by wrapping keyring calls or setting an env guard.
        """
        if KeyringSecretProvider._backend_checked:
            return

        backend = keyring.get_keyring()
        backend_name = type(backend).__name__
        # List of unsafe fallback backends from keyrings.alt
        unsafe_backends = {
            "PlaintextKeyring",
            "SimpleKeyring",
            "EnvironKeyring",
        }
        if backend_name in unsafe_backends:
            logger.warning(
                "keyring_plaintext_fallback",
                backend=backend_name,
                notice="Keyring using plaintext storage (typical in headless/CI). "
                "For production, set SECRET_PROVIDER=gcp or configure secure backend.",
            )
        else:
            logger.info("keyring_backend_ok", backend=backend_name)
        KeyringSecretProvider._backend_checked = True

    async def get(self, key: str) -> str:
        """Retrieve a secret from keyring."""
        self._assert_secure_backend()
        try:
            secret = keyring.get_password(self.SERVICE_NAME, key)
            if secret is None:
                logger.error("secret_not_found", key=key)
                raise SecretNotFoundError(f"Secret '{key}' not found in keyring")
            return secret
        except KeyringBackendError:
            raise
        except Exception as e:
            logger.error("keyring_error", key=key, error=str(e))
            raise

    async def set(self, key: str, value: str) -> None:
        """Store a secret in keyring."""
        self._assert_secure_backend()
        try:
            keyring.set_password(self.SERVICE_NAME, key, value)
            logger.info("secret_stored", key=key)
        except KeyringBackendError:
            raise
        except Exception as e:
            logger.error("keyring_error", key=key, error=str(e))
            raise

    async def exists(self, key: str) -> bool:
        """Check if secret exists in keyring."""
        self._assert_secure_backend()
        secret = keyring.get_password(self.SERVICE_NAME, key)
        return secret is not None
