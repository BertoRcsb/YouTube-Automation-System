from typing import Protocol


class SecretProvider(Protocol):
    """Interface for secret management."""

    async def get(self, key: str) -> str:
        """
        Retrieve a secret by key.

        Args:
            key: Secret key identifier

        Returns:
            Secret value

        Raises:
            SecretNotFoundError: If secret doesn't exist
        """
        ...

    async def set(self, key: str, value: str) -> None:
        """
        Store a secret.

        Args:
            key: Secret key identifier
            value: Secret value
        """
        ...

    async def exists(self, key: str) -> bool:
        """Check if secret exists."""
        ...
