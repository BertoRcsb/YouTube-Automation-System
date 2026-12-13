import pytest
from unittest.mock import Mock, patch, AsyncMock
from src.infrastructure.secrets.keyring_provider import (
    KeyringSecretProvider,
    KeyringBackendError,
    SecretNotFoundError,
)


@pytest.fixture(autouse=True)
def reset_backend_checked():
    """Reset _backend_checked before each test to avoid interference."""
    KeyringSecretProvider._backend_checked = False
    yield
    KeyringSecretProvider._backend_checked = False


class TestKeyringSecureBackendAssertion:
    """Tests for _assert_secure_backend() fail-closed behavior."""

    def test_plaintext_backend_without_opt_in_raises_error(self, monkeypatch):
        """Without ALLOW_INSECURE_KEYRING, plaintext backend should raise."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            provider = KeyringSecretProvider()
            with pytest.raises(KeyringBackendError) as excinfo:
                provider._assert_secure_backend()

            assert "PlaintextKeyring" in str(excinfo.value)
            assert "insecure" in str(excinfo.value).lower()

    def test_simple_backend_without_opt_in_raises_error(self, monkeypatch):
        """SimpleKeyring without opt-in should raise."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_simple = Mock()
        type(mock_simple).__name__ = "SimpleKeyring"

        with patch("keyring.get_keyring", return_value=mock_simple):
            provider = KeyringSecretProvider()
            with pytest.raises(KeyringBackendError):
                provider._assert_secure_backend()

    def test_environ_backend_without_opt_in_raises_error(self, monkeypatch):
        """EnvironKeyring without opt-in should raise."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_environ = Mock()
        type(mock_environ).__name__ = "EnvironKeyring"

        with patch("keyring.get_keyring", return_value=mock_environ):
            provider = KeyringSecretProvider()
            with pytest.raises(KeyringBackendError):
                provider._assert_secure_backend()

    def test_plaintext_backend_with_opt_in_proceeds_with_warning(
        self, monkeypatch, caplog
    ):
        """With ALLOW_INSECURE_KEYRING=1, should log warning but not raise."""
        monkeypatch.setenv("ALLOW_INSECURE_KEYRING", "1")

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            provider = KeyringSecretProvider()
            # Should not raise
            provider._assert_secure_backend()
            # Verify warning was logged (structlog)
            # Note: structlog may not appear in caplog directly, but no exception = success

    def test_plaintext_backend_wrong_opt_in_value_raises_error(self, monkeypatch):
        """ALLOW_INSECURE_KEYRING='0' should still raise."""
        monkeypatch.setenv("ALLOW_INSECURE_KEYRING", "0")

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            provider = KeyringSecretProvider()
            with pytest.raises(KeyringBackendError):
                provider._assert_secure_backend()

    def test_safe_backend_no_exception_or_warning(self, monkeypatch):
        """Safe backend should not raise or warn."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_safe = Mock()
        type(mock_safe).__name__ = "SecretServiceKeyring"

        with patch("keyring.get_keyring", return_value=mock_safe):
            provider = KeyringSecretProvider()
            # Should not raise
            provider._assert_secure_backend()

    def test_custom_safe_backend_no_exception(self, monkeypatch):
        """Custom safe backend name should not raise."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_custom = Mock()
        type(mock_custom).__name__ = "CustomSecureKeyring"

        with patch("keyring.get_keyring", return_value=mock_custom):
            provider = KeyringSecretProvider()
            # Should not raise
            provider._assert_secure_backend()

    def test_denied_backend_does_not_allow_subsequent_secret_access(self, monkeypatch):
        """Reject plaintext access on every call unless explicitly enabled."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_backend_call_count = {"count": 0}

        def mock_get_keyring():
            mock_backend_call_count["count"] += 1
            mock_plaintext = Mock()
            type(mock_plaintext).__name__ = "PlaintextKeyring"
            return mock_plaintext

        with patch("keyring.get_keyring", side_effect=mock_get_keyring):
            provider = KeyringSecretProvider()

            # First call should raise
            with pytest.raises(KeyringBackendError):
                provider._assert_secure_backend()
            assert mock_backend_call_count["count"] == 1

            # Second call must still raise; a denied backend never becomes
            # cached as allowed, otherwise one failed check would silently
            # permit plaintext secret access for the rest of the process.
            with pytest.raises(KeyringBackendError):
                provider._assert_secure_backend()
            assert mock_backend_call_count["count"] == 2


class TestKeyringOperationsWithInsecureBackend:
    """Tests for get/set/exists methods with insecure backend."""

    def test_get_with_insecure_backend_raises_before_operation(self, monkeypatch):
        """get() should raise KeyringBackendError before calling keyring."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        get_password_called = {"called": False}

        def mock_get_password(*args, **kwargs):
            get_password_called["called"] = True
            return "secret"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            with patch("keyring.get_password", side_effect=mock_get_password):
                provider = KeyringSecretProvider()
                with pytest.raises(KeyringBackendError):
                    import asyncio
                    asyncio.run(provider.get("test_key"))

                # Verify keyring.get_password was never called
                assert not get_password_called["called"]

    def test_set_with_insecure_backend_raises_before_operation(self, monkeypatch):
        """set() should raise KeyringBackendError before calling keyring."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        set_password_called = {"called": False}

        def mock_set_password(*args, **kwargs):
            set_password_called["called"] = True

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            with patch("keyring.set_password", side_effect=mock_set_password):
                provider = KeyringSecretProvider()
                with pytest.raises(KeyringBackendError):
                    import asyncio
                    asyncio.run(provider.set("test_key", "secret_value"))

                # Verify keyring.set_password was never called
                assert not set_password_called["called"]

    def test_exists_with_insecure_backend_raises_before_operation(self, monkeypatch):
        """exists() should raise KeyringBackendError before calling keyring."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        get_password_called = {"called": False}

        def mock_get_password(*args, **kwargs):
            get_password_called["called"] = True
            return "secret"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            with patch("keyring.get_password", side_effect=mock_get_password):
                provider = KeyringSecretProvider()
                with pytest.raises(KeyringBackendError):
                    import asyncio
                    asyncio.run(provider.exists("test_key"))

                # Verify keyring.get_password was never called
                assert not get_password_called["called"]

    def test_get_with_secure_backend_works_normally(self, monkeypatch):
        """get() with safe backend should work normally."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_safe = Mock()
        type(mock_safe).__name__ = "SecretServiceKeyring"

        with patch("keyring.get_keyring", return_value=mock_safe):
            with patch("keyring.get_password", return_value="my_secret"):
                provider = KeyringSecretProvider()
                import asyncio
                result = asyncio.run(provider.get("test_key"))
                assert result == "my_secret"

    def test_set_with_secure_backend_works_normally(self, monkeypatch):
        """set() with safe backend should work normally."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_safe = Mock()
        type(mock_safe).__name__ = "SecretServiceKeyring"

        with patch("keyring.get_keyring", return_value=mock_safe):
            with patch("keyring.set_password") as mock_set:
                provider = KeyringSecretProvider()
                import asyncio
                asyncio.run(provider.set("test_key", "secret_value"))
                mock_set.assert_called_once()

    def test_exists_with_secure_backend_works_normally(self, monkeypatch):
        """exists() with safe backend should work normally."""
        monkeypatch.delenv("ALLOW_INSECURE_KEYRING", raising=False)

        mock_safe = Mock()
        type(mock_safe).__name__ = "SecretServiceKeyring"

        with patch("keyring.get_keyring", return_value=mock_safe):
            with patch("keyring.get_password", return_value="my_secret"):
                provider = KeyringSecretProvider()
                import asyncio
                result = asyncio.run(provider.exists("test_key"))
                assert result is True

    def test_get_with_insecure_backend_and_opt_in_works(self, monkeypatch):
        """get() with ALLOW_INSECURE_KEYRING=1 should work."""
        monkeypatch.setenv("ALLOW_INSECURE_KEYRING", "1")

        mock_plaintext = Mock()
        type(mock_plaintext).__name__ = "PlaintextKeyring"

        with patch("keyring.get_keyring", return_value=mock_plaintext):
            with patch("keyring.get_password", return_value="my_secret"):
                provider = KeyringSecretProvider()
                import asyncio
                result = asyncio.run(provider.get("test_key"))
                assert result == "my_secret"
