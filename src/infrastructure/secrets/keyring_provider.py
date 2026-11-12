import os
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
        """Fail closed if keyring is using an insecure plaintext backend.

        Called lazily on first use. In production headless environments (WSL2, CI),
        the keyring may fall back to plaintext storage. This method raises
        KeyringBackendError unless explicitly opted in via ALLOW_INSECURE_KEYRING=1.

        Set SECRET_PROVIDER=gcp or configure a secure keyring backend to avoid this.
        For local dev/test, set ALLOW_INSECURE_KEYRING=1 to proceed with a warning.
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
            allow_insecure = os.environ.get("ALLOW_INSECURE_KEYRING", "").strip()
            if allow_insecure == "1":
                logger.warning(
                    "keyring_plaintext_fallback",
                    backend=backend_name,
                    notice="Keyring using plaintext storage (typical in headless/CI). "
                    "For production, set SECRET_PROVIDER=gcp or configure secure backend.",
                )
            else:
                KeyringSecretProvider._backend_checked = True
                raise KeyringBackendError(
                    f"Keyring backend '{backend_name}' is insecure (plaintext storage). "
                    "Set SECRET_PROVIDER=gcp or configure a secure backend. "
                    "For local dev/test, set ALLOW_INSECURE_KEYRING=1 to opt in."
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
