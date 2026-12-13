"""Composition root for secret providers.

Fail-closed by design: an unrecognized or not-yet-implemented SECRET_PROVIDER
raises instead of silently falling back to the local keyring. A silent fallback
would mean an operator who configured a managed secret store in production
would get local plaintext-capable storage without any signal.
"""

from os import getenv

from src.application.ports.secret_provider import SecretProvider
from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider
from src.infrastructure.secrets.windows_dpapi_provider import WindowsDpapiSecretProvider

_DEFAULT_PROVIDER = "keyring"


def get_secret_provider() -> SecretProvider:
    """Build the SecretProvider named by the SECRET_PROVIDER env var.

    Raises:
        ValueError: the value is unrecognized, or names a provider that is
            declared but not wired up (currently: ``gcp``).
    """
    name = (getenv("SECRET_PROVIDER") or _DEFAULT_PROVIDER).strip().lower()

    if name == "keyring":
        return KeyringSecretProvider()

    if name in {"windows-dpapi", "windows_dpapi", "dpapi"}:
        return WindowsDpapiSecretProvider()

    if name == "gcp":
        # The GCP Secret Manager adapter was deleted as dead code; returning
        # the keyring here would put production secrets in the wrong store.
        raise ValueError(
            "Unknown secret provider: 'gcp' is not wired up. "
            "Use SECRET_PROVIDER=keyring, or implement the GCP adapter first."
        )

    raise ValueError(
        f"Unknown secret provider: {name!r}. Supported values: "
        "'keyring', 'windows-dpapi'."
    )


__all__ = ["KeyringSecretProvider", "WindowsDpapiSecretProvider", "get_secret_provider"]
