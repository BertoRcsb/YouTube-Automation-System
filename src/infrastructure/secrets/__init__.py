from os import getenv

from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider


def get_secret_provider():
    """Factory honoring SECRET_PROVIDER env var."""
    if getenv("SECRET_PROVIDER") == "gcp":
        # Future: return GCP SM provider (currently unreachable)
        pass
    return KeyringSecretProvider()


__all__ = ["KeyringSecretProvider", "get_secret_provider"]
