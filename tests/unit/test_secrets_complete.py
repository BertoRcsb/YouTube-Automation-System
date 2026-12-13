"""Complete secrets provider tests — ETAPA 5: SECRETS >= 95%."""

import contextlib
from unittest.mock import patch, Mock

import pytest

from src.infrastructure.secrets.keyring_provider import (
    KeyringSecretProvider,
    SecretNotFoundError,
)


@pytest.fixture(autouse=True)
def mock_safe_keyring_backend():
    """Mock keyring backend to a safe backend for all tests in this module."""
    KeyringSecretProvider._backend_checked = False
    mock_backend = Mock()
    type(mock_backend).__name__ = "SecretServiceKeyring"

    with patch("keyring.get_keyring", return_value=mock_backend):
        yield

    KeyringSecretProvider._backend_checked = False


@pytest.mark.unit
class TestKeyringSecretProvider:
    """Complete test suite for KeyringSecretProvider."""

    @pytest.fixture
    def provider(self):
        """Create secret provider."""
        return KeyringSecretProvider()

    # ========================================================================
    # TEST: HAPPY PATH - GET SECRET
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_secret_success(self, provider):
        """Test successfully retrieving a secret."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = "my_secret_token"

            result = await provider.get("YT_REFRESH_TOKEN")

            assert result == "my_secret_token"
            mock_get.assert_called_once_with("youtube-automation", "YT_REFRESH_TOKEN")

    @pytest.mark.asyncio
    async def test_get_secret_returns_exact_value(self, provider):
        """Test that returned secret matches stored value."""
        test_secret = "super_secret_value_12345"

        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = test_secret

            result = await provider.get("AUTH_TOKEN")

            assert result == test_secret

    # ========================================================================
    # TEST: SECRET NOT FOUND
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_secret_not_found(self, provider):
        """Test retrieving non-existent secret raises error."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = None

            with pytest.raises(SecretNotFoundError, match="Secret 'MISSING_KEY' not found"):
                await provider.get("MISSING_KEY")

    @pytest.mark.asyncio
    async def test_get_secret_checks_correct_service(self, provider):
        """Test that get checks the correct service."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = "token"

            await provider.get("TEST_KEY")

            # Verify correct service name
            mock_get.assert_called_once_with("youtube-automation", "TEST_KEY")

    # ========================================================================
    # TEST: HAPPY PATH - SET SECRET
    # ========================================================================

    @pytest.mark.asyncio
    async def test_set_secret_success(self, provider):
        """Test successfully storing a secret."""
        with patch("keyring.set_password") as mock_set:
            await provider.set("NEW_KEY", "new_secret_value")

            mock_set.assert_called_once_with("youtube-automation", "NEW_KEY", "new_secret_value")

    @pytest.mark.asyncio
    async def test_set_secret_with_complex_value(self, provider):
        """Test storing secret with complex value (Base64, JSON, etc)."""
        complex_value = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0"

        with patch("keyring.set_password") as mock_set:
            await provider.set("JWT_TOKEN", complex_value)

            mock_set.assert_called_once_with("youtube-automation", "JWT_TOKEN", complex_value)

    @pytest.mark.asyncio
    async def test_set_secret_overwrites_existing(self, provider):
        """Test that setting a secret overwrites existing value."""
        with patch("keyring.set_password") as mock_set:
            # Set twice with different values
            await provider.set("KEY", "value1")
            await provider.set("KEY", "value2")

            # Both calls should succeed
            assert mock_set.call_count == 2

    # ========================================================================
    # TEST: HAPPY PATH - EXISTS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_exists_returns_true_when_secret_exists(self, provider):
        """Test exists returns true for existing secret."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = "some_secret"

            result = await provider.exists("EXISTING_KEY")

            assert result is True

    @pytest.mark.asyncio
    async def test_exists_returns_false_when_secret_missing(self, provider):
        """Test exists returns false for missing secret."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = None

            result = await provider.exists("MISSING_KEY")

            assert result is False

    # ========================================================================
    # TEST: ERROR HANDLING - GET
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_keyring_error_propagates(self, provider):
        """Test that keyring errors are propagated."""
        with patch("keyring.get_password") as mock_get:
            mock_get.side_effect = Exception("Keyring backend error")

            with pytest.raises(Exception, match="Keyring backend error"):
                await provider.get("ANY_KEY")

    @pytest.mark.asyncio
    async def test_get_permission_denied_error(self, provider):
        """Test handling of permission denied error."""
        with patch("keyring.get_password") as mock_get:
            mock_get.side_effect = PermissionError("Access denied to keyring")

            with pytest.raises(PermissionError):
                await provider.get("KEY")

    # ========================================================================
    # TEST: ERROR HANDLING - SET
    # ========================================================================

    @pytest.mark.asyncio
    async def test_set_keyring_error_propagates(self, provider):
        """Test that keyring errors during set are propagated."""
        with patch("keyring.set_password") as mock_set:
            mock_set.side_effect = Exception("Keyring backend unavailable")

            with pytest.raises(Exception, match="Keyring backend unavailable"):
                await provider.set("KEY", "value")

    @pytest.mark.asyncio
    async def test_set_permission_denied_error(self, provider):
        """Test handling of permission denied during set."""
        with patch("keyring.set_password") as mock_set:
            mock_set.side_effect = PermissionError("Cannot write to keyring")

            with pytest.raises(PermissionError):
                await provider.set("KEY", "value")

    # ========================================================================
    # TEST: SECRET REDACTION
    # ========================================================================

    @pytest.mark.asyncio
    async def test_secret_not_logged_in_errors(self, provider):
        """Test that secrets are not leaked in error messages (implicit via exception type)."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = None

            try:
                await provider.get("LEAKED_KEY")
            except SecretNotFoundError as e:
                # Error message should contain key name but not value
                assert "LEAKED_KEY" in str(e)
                assert "secret" in str(e).lower()

    # ========================================================================
    # TEST: SERVICE NAME CONSTANT
    # ========================================================================

    @pytest.mark.asyncio
    async def test_uses_correct_service_name(self, provider):
        """Test that provider uses correct service name throughout."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = None

            with contextlib.suppress(SecretNotFoundError):
                await provider.get("TEST")

            # Verify service name is 'youtube-automation'
            call_args = mock_get.call_args[0]
            assert call_args[0] == "youtube-automation"

    # ========================================================================
    # TEST: ASYNC BEHAVIOR
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_is_async(self, provider):
        """Test that get is truly async."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = "token"

            # Should be awaitable
            result = await provider.get("KEY")
            assert result == "token"

    @pytest.mark.asyncio
    async def test_set_is_async(self, provider):
        """Test that set is truly async."""
        with patch("keyring.set_password") as mock_set:
            # Should be awaitable
            await provider.set("KEY", "value")
            mock_set.assert_called_once()

    @pytest.mark.asyncio
    async def test_exists_is_async(self, provider):
        """Test that exists is truly async."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = "token"

            # Should be awaitable
            result = await provider.exists("KEY")
            assert result is True

    # ========================================================================
    # TEST: SPECIAL CHARACTERS IN SECRETS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_secret_with_special_characters(self, provider):
        """Test handling secrets with special characters."""
        special_secret = "p@ssw0rd!#$%^&*()_+-=[]{}|;:,.<>?"

        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = special_secret

            result = await provider.get("SPECIAL_KEY")

            assert result == special_secret

    @pytest.mark.asyncio
    async def test_secret_with_unicode(self, provider):
        """Test handling secrets with unicode characters."""
        unicode_secret = "token_🔑_secure_🔐"

        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = unicode_secret

            result = await provider.get("UNICODE_KEY")

            assert result == unicode_secret

    @pytest.mark.asyncio
    async def test_empty_string_secret(self, provider):
        """Test storing and retrieving empty string (edge case)."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = ""

            result = await provider.get("EMPTY_KEY")

            # Empty string is still a valid secret
            assert result == ""
            assert isinstance(result, str)

    # ========================================================================
    # TEST: LONG SECRETS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_very_long_secret(self, provider):
        """Test handling very long secrets (e.g., certificates, keys)."""
        long_secret = "a" * 10000  # 10KB secret

        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = long_secret

            result = await provider.get("LONG_KEY")

            assert result == long_secret
            assert len(result) == 10000

    # ========================================================================
    # TEST: MULTIPLE SECRETS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_get_multiple_different_secrets(self, provider):
        """Test retrieving multiple different secrets."""
        secrets = {
            "YT_REFRESH_TOKEN": "refresh_token_123",
            "YT_ACCESS_TOKEN": "access_token_456",
            "OAUTH_SECRET": "oauth_secret_789",
        }

        with patch("keyring.get_password") as mock_get:

            def get_secret(service, key):
                return secrets.get(key)

            mock_get.side_effect = get_secret

            result1 = await provider.get("YT_REFRESH_TOKEN")
            result2 = await provider.get("YT_ACCESS_TOKEN")
            result3 = await provider.get("OAUTH_SECRET")

            assert result1 == "refresh_token_123"
            assert result2 == "access_token_456"
            assert result3 == "oauth_secret_789"
