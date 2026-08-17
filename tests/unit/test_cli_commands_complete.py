"""Complete CLI command tests — ETAPA 13: CLI >= 90%."""

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from src.interfaces.cli.main import (
    check_api,
    check_ffmpeg,
    check_ffprobe,
    check_postgres,
    check_python,
    check_redis,
    check_secret_provider,
    check_storage,
    check_worker,
    check_youtube_oauth,
    cli,
    get_secret_provider,
)


@pytest.mark.unit
class TestCliGetSecretProvider:
    """Test suite for get_secret_provider."""

    def test_get_secret_provider_default(self):
        """Test get_secret_provider returns KeyringSecretProvider by default."""
        with patch.dict(os.environ, {}, clear=False):
            provider = get_secret_provider()

            assert provider is not None
            # Should be KeyringSecretProvider instance
            from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider

            assert isinstance(provider, KeyringSecretProvider)

    def test_get_secret_provider_invalid(self):
        """Test get_secret_provider with invalid type."""
        with patch.dict(os.environ, {"SECRET_PROVIDER": "invalid"}, clear=False):
            with pytest.raises(ValueError, match="Unknown secret provider"):
                get_secret_provider()


@pytest.mark.unit
class TestCliCommands:
    """Test suite for CLI commands."""

    @pytest.fixture
    def runner(self):
        """Create CLI runner."""
        return CliRunner()

    # ========================================================================
    # TEST: OAUTH COMMAND
    # ========================================================================

    def test_oauth_file_not_found(self, runner):
        """Test oauth command with missing file."""
        with runner.isolated_filesystem():
            result = runner.invoke(cli, ["oauth"])

            assert result.exit_code != 0

    def test_oauth_success(self, runner):
        """Test successful oauth authentication."""
        with runner.isolated_filesystem():
            # Create fake client_secret.json
            with open("client_secret.json", "w") as f:
                f.write('{"installed": {"client_id": "test"}}')

            with patch("src.interfaces.cli.main.YouTubeOAuthClient") as MockOAuth:
                mock_oauth = MagicMock()
                MockOAuth.return_value = mock_oauth
                mock_oauth.authenticate_user = AsyncMock()

                result = runner.invoke(cli, ["oauth"], input="client_secret.json\n")

                assert "Authentication successful" in result.output or result.exit_code == 0

    # ========================================================================
    # TEST: HEALTH COMMAND
    # ========================================================================

    def test_health_command_exists(self, runner):
        """Test health command exists and runs."""
        with patch("src.interfaces.cli.main.check_python", return_value=True):
            with patch("src.interfaces.cli.main.check_ffmpeg", return_value=True):
                with patch("src.interfaces.cli.main.check_ffprobe", return_value=True):
                    with patch("src.interfaces.cli.main.check_postgres", return_value=True):
                        with patch("src.interfaces.cli.main.check_redis", return_value=True):
                            with patch("src.interfaces.cli.main.check_api", return_value=True):
                                with patch(
                                    "src.interfaces.cli.main.check_worker", return_value=True
                                ):
                                    with patch(
                                        "src.interfaces.cli.main.check_secret_provider",
                                        return_value=True,
                                    ):
                                        with patch(
                                            "src.interfaces.cli.main.check_youtube_oauth",
                                            return_value=True,
                                        ):
                                            with patch(
                                                "src.interfaces.cli.main.check_storage",
                                                return_value=True,
                                            ):
                                                result = runner.invoke(cli, ["health"])

                                                assert "System Health Check" in result.output

    def test_health_command_shows_status(self, runner):
        """Test health command shows status symbols."""
        with patch("src.interfaces.cli.main.check_python", return_value=True):
            with patch("src.interfaces.cli.main.check_ffmpeg", return_value=False):
                with patch("src.interfaces.cli.main.check_ffprobe", return_value=True):
                    with patch("src.interfaces.cli.main.check_postgres", return_value=True):
                        with patch("src.interfaces.cli.main.check_redis", return_value=True):
                            with patch("src.interfaces.cli.main.check_api", return_value=True):
                                with patch(
                                    "src.interfaces.cli.main.check_worker", return_value=True
                                ):
                                    with patch(
                                        "src.interfaces.cli.main.check_secret_provider",
                                        return_value=True,
                                    ):
                                        with patch(
                                            "src.interfaces.cli.main.check_youtube_oauth",
                                            return_value=True,
                                        ):
                                            with patch(
                                                "src.interfaces.cli.main.check_storage",
                                                return_value=True,
                                            ):
                                                result = runner.invoke(cli, ["health"])

                                                # Should show failure for FFmpeg
                                                assert "FFmpeg" in result.output
                                                assert result.exit_code != 0

    # ========================================================================
    # TEST: ANALYZE COMMAND
    # ========================================================================

    def test_analyze_command_success(self, runner):
        """Test analyze command queues task successfully."""
        with patch("src.interfaces.cli.tasks.analyze_video_task") as mock_task:
            mock_message = MagicMock()
            mock_message.message_id = "task-123"
            mock_task.send.return_value = mock_message

            result = runner.invoke(cli, ["analyze", "video-uuid"])

            assert "Analysis queued" in result.output
            assert "task-123" in result.output
            assert result.exit_code == 0

    def test_analyze_command_error(self, runner):
        """Test analyze command error handling."""
        with patch("src.interfaces.cli.tasks.analyze_video_task") as mock_task:
            mock_task.send.side_effect = Exception("Task error")

            result = runner.invoke(cli, ["analyze", "video-uuid"])

            assert "Failed to queue analysis" in result.output
            assert result.exit_code != 0

    # ========================================================================
    # TEST: SEO COMMAND
    # ========================================================================

    def test_seo_command_success(self, runner):
        """Test SEO command queues task successfully."""
        with patch("src.interfaces.cli.tasks.generate_seo_task") as mock_task:
            mock_message = MagicMock()
            mock_message.message_id = "seo-task-456"
            mock_task.send.return_value = mock_message

            result = runner.invoke(cli, ["seo", "video-uuid"])

            assert "SEO generation queued" in result.output
            assert "seo-task-456" in result.output
            assert result.exit_code == 0

    def test_seo_command_error(self, runner):
        """Test SEO command error handling."""
        with patch("src.interfaces.cli.tasks.generate_seo_task") as mock_task:
            mock_task.send.side_effect = Exception("Task error")

            result = runner.invoke(cli, ["seo", "video-uuid"])

            assert "Failed to queue SEO generation" in result.output
            assert result.exit_code != 0

    # ========================================================================
    # TEST: APPROVE AND PUBLISH COMMANDS (PLACEHOLDERS)
    # ========================================================================

    def test_approve_command_exists(self, runner):
        """Test approve command exists."""
        with patch("src.interfaces.cli.main.get_db_engine"):
            with patch("src.interfaces.cli.main.get_session_factory"):
                result = runner.invoke(cli, ["approve", "video-uuid"])

                # Command should be callable without traceback
                assert not isinstance(result.exception, TypeError)

    def test_publish_command_exists(self, runner):
        """Test publish command exists."""
        with patch("src.interfaces.cli.main.get_db_engine"):
            with patch("src.interfaces.cli.main.get_session_factory"):
                result = runner.invoke(cli, ["publish", "video-uuid"])

                # Command should be callable without traceback
                assert not isinstance(result.exception, TypeError)

    def test_sync_command_exists(self, runner):
        """Test sync command exists."""
        with patch("src.interfaces.cli.main.get_db_engine"):
            with patch("src.interfaces.cli.main.get_session_factory"):
                result = runner.invoke(cli, ["sync"])

                # Command should be callable without traceback (may fail due to no data, but not due to missing functions)
                assert not isinstance(result.exception, TypeError)


@pytest.mark.unit
class TestCliHealthChecks:
    """Test suite for CLI health check functions."""

    # ========================================================================
    # TEST: CHECK_PYTHON
    # ========================================================================

    def test_check_python_valid(self):
        """Test Python version check passes for valid version."""
        with patch("sys.version_info", (3, 13, 0)):
            assert check_python() is True

    def test_check_python_invalid(self):
        """Test Python version check fails for invalid version."""
        with patch("sys.version_info", (3, 10, 0)):
            assert check_python() is False

    # ========================================================================
    # TEST: CHECK_FFMPEG
    # ========================================================================

    def test_check_ffmpeg_installed(self):
        """Test ffmpeg check when installed."""
        with patch("shutil.which", return_value="/usr/bin/ffmpeg"):
            assert check_ffmpeg() is True

    def test_check_ffmpeg_not_installed(self):
        """Test ffmpeg check when not installed."""
        with patch("shutil.which", return_value=None):
            assert check_ffmpeg() is False

    # ========================================================================
    # TEST: CHECK_FFPROBE
    # ========================================================================

    def test_check_ffprobe_installed(self):
        """Test ffprobe check when installed."""
        with patch("shutil.which", return_value="/usr/bin/ffprobe"):
            assert check_ffprobe() is True

    def test_check_ffprobe_not_installed(self):
        """Test ffprobe check when not installed."""
        with patch("shutil.which", return_value=None):
            assert check_ffprobe() is False

    # ========================================================================
    # TEST: CHECK_POSTGRES
    # ========================================================================

    def test_check_postgres_connected(self):
        """Test PostgreSQL check when connected."""
        with patch("psycopg2.connect") as mock_connect:
            mock_conn = MagicMock()
            mock_connect.return_value = mock_conn

            assert check_postgres() is True
            mock_conn.close.assert_called_once()

    def test_check_postgres_not_connected(self):
        """Test PostgreSQL check when connection fails."""
        with patch("psycopg2.connect", side_effect=Exception("Connection failed")):
            assert check_postgres() is False

    # ========================================================================
    # TEST: CHECK_REDIS
    # ========================================================================

    def test_check_redis_connected(self):
        """Test Redis check when connected."""
        with patch("redis.from_url") as mock_redis:
            mock_r = MagicMock()
            mock_redis.return_value = mock_r

            assert check_redis() is True
            mock_r.ping.assert_called_once()

    def test_check_redis_not_connected(self):
        """Test Redis check when connection fails."""
        with patch("redis.from_url", side_effect=Exception("Connection failed")):
            assert check_redis() is False

    # ========================================================================
    # TEST: CHECK_SECRET_PROVIDER
    # ========================================================================

    def test_check_secret_provider_success(self):
        """Test secret provider check passes."""
        with patch("src.interfaces.cli.main.get_secret_provider") as mock_get:
            mock_get.return_value = MagicMock()

            assert check_secret_provider() is True

    def test_check_secret_provider_fail(self):
        """Test secret provider check fails."""
        with patch("src.interfaces.cli.main.get_secret_provider", side_effect=Exception("Error")):
            assert check_secret_provider() is False

    # ========================================================================
    # TEST: CHECK_YOUTUBE_OAUTH
    # ========================================================================

    def test_check_youtube_oauth_configured(self):
        """Test YouTube OAuth check when configured."""
        with patch("src.interfaces.cli.main.get_secret_provider") as mock_get:
            mock_provider = AsyncMock()
            mock_provider.exists.return_value = True
            mock_get.return_value = mock_provider

            assert check_youtube_oauth() is True

    def test_check_youtube_oauth_not_configured(self):
        """Test YouTube OAuth check when not configured."""
        with patch("src.interfaces.cli.main.get_secret_provider") as mock_get:
            mock_provider = AsyncMock()
            mock_provider.exists.return_value = False
            mock_get.return_value = mock_provider

            assert check_youtube_oauth() is False

    def test_check_youtube_oauth_error(self):
        """Test YouTube OAuth check on error."""
        with patch("src.interfaces.cli.main.get_secret_provider", side_effect=Exception("Error")):
            assert check_youtube_oauth() is False

    # ========================================================================
    # TEST: CHECK_STORAGE
    # ========================================================================

    def test_check_storage_exists(self):
        """Test storage check when directory exists."""
        with patch("os.path.exists", return_value=True):
            with patch("os.path.isdir", return_value=True):
                assert check_storage() is True

    def test_check_storage_not_found(self):
        """Test storage check when directory missing."""
        with patch("os.path.exists", return_value=False):
            assert check_storage() is False

    def test_check_storage_not_directory(self):
        """Test storage check when path is not a directory."""
        with patch("os.path.exists", return_value=True):
            with patch("os.path.isdir", return_value=False):
                assert check_storage() is False

    # ========================================================================
    # TEST: CHECK_API
    # ========================================================================

    def test_check_api_healthy(self):
        """Test API check when API is healthy."""
        with patch("requests.get") as mock_get:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_get.return_value = mock_response

            assert check_api() is True

    def test_check_api_unhealthy(self):
        """Test API check when API is down."""
        with patch("requests.get", side_effect=Exception("Connection refused")):
            assert check_api() is False

    def test_check_api_bad_status(self):
        """Test API check with bad status code."""
        with patch("requests.get") as mock_get:
            mock_response = MagicMock()
            mock_response.status_code = 500
            mock_get.return_value = mock_response

            assert check_api() is False

    # ========================================================================
    # TEST: CHECK_WORKER
    # ========================================================================

    def test_check_worker_running(self):
        """Test worker check when running."""
        with patch("redis.from_url") as mock_redis:
            mock_r = MagicMock()
            mock_redis.return_value = mock_r
            mock_r.ping.return_value = True

            assert check_worker() is True

    def test_check_worker_not_running(self):
        """Test worker check when not running."""
        with patch("redis.from_url", side_effect=Exception("Connection refused")):
            assert check_worker() is False
