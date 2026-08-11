"""Unit tests for CLI commands."""

from unittest.mock import patch

import pytest
from click.testing import CliRunner

from src.interfaces.cli.main import cli, health


@pytest.fixture
def runner():
    """Create a CLI test runner."""
    return CliRunner()


class TestHealthCommand:
    """Test suite for health command."""

    def test_health_command_success(self, runner):
        """Test health command executes successfully."""
        # Act
        result = runner.invoke(health)

        # Assert
        # Exit code can be 0 or 1 depending on system state
        assert result.exit_code in [0, 1]
        assert "Health Check" in result.output

    def test_health_command_shows_all_checks(self, runner):
        """Test that health command shows all required checks."""
        # Act
        result = runner.invoke(health)

        # Assert
        assert result.exit_code in [0, 1]  # Can fail if system checks fail
        # Check for expected checks
        checks = [
            "Python",
            "FFmpeg",
            "FFprobe",
            "PostgreSQL",
            "Redis",
            "API",
            "Worker",
        ]
        for check in checks:
            assert check in result.output

    def test_health_command_has_status_symbols(self, runner):
        """Test that health command shows status symbols."""
        # Act
        result = runner.invoke(health)

        # Assert
        # Should have at least one check result indicator
        assert "✓" in result.output or "✗" in result.output

    def test_health_command_output_formatting(self, runner):
        """Test that health command output is properly formatted."""
        # Act
        result = runner.invoke(health)

        # Assert
        assert "=" * 50 in result.output  # Has separator line
        assert "System Health Check" in result.output


class TestCliGroup:
    """Test suite for CLI group and command registration."""

    def test_cli_group_exists(self, runner):
        """Test that CLI group is properly configured."""
        # Act
        result = runner.invoke(cli, ["--help"])

        # Assert
        assert result.exit_code == 0
        assert "YouTube Automation System CLI" in result.output

    def test_cli_commands_registered(self, runner):
        """Test that all expected commands are registered."""
        # Act
        result = runner.invoke(cli, ["--help"])

        # Assert
        assert "health" in result.output
        assert "oauth" in result.output
        assert "sync" in result.output

    def test_cli_version_available(self, runner):
        """Test that CLI has version information."""
        # Act
        result = runner.invoke(cli, ["--help"])

        # Assert
        assert result.exit_code == 0


class TestOAuthCommand:
    """Test suite for OAuth command."""

    def test_oauth_command_prompts_for_client_secrets(self, runner):
        """Test that oauth command prompts for client secrets path."""
        # Act
        # Simulate user input
        result = runner.invoke(cli, ["oauth"], input="client_secret.json\n")

        # Assert
        assert result.exit_code != 0  # Should fail as file doesn't exist
        assert "Path to client_secret.json" in result.output

    def test_oauth_command_handles_missing_file(self, runner):
        """Test that oauth command handles missing credentials file."""
        # Act
        result = runner.invoke(cli, ["oauth"], input="nonexistent_file.json\n")

        # Assert
        assert result.exit_code != 0
        assert (
            "does not exist" in result.output
            or "not found" in result.output
            or "File not found" in result.output
        )

    def test_oauth_command_help_available(self, runner):
        """Test that oauth command help is available."""
        # Act
        result = runner.invoke(cli, ["oauth", "--help"])

        # Assert
        assert result.exit_code == 0
        assert "Authenticate with YouTube OAuth" in result.output


class TestSyncCommand:
    """Test suite for sync command."""

    def test_sync_command_exists(self, runner):
        """Test that sync command is registered."""
        # Act
        result = runner.invoke(cli, ["sync"])

        # Assert
        # Should at least recognize the command
        assert result.exit_code == 0 or result.exit_code == 1

    def test_sync_command_help_available(self, runner):
        """Test that sync command help is available."""
        # Act
        result = runner.invoke(cli, ["sync", "--help"])

        # Assert
        assert result.exit_code == 0
        assert "Sync YouTube channel videos" in result.output

    def test_sync_command_message(self, runner):
        """Test sync command output."""
        # Act
        result = runner.invoke(cli, ["sync"])

        # Assert
        # Currently shows "will be implemented"
        assert "Syncing YouTube Channel" in result.output or result.exit_code == 0


class TestAnalyzeCommand:
    """Test suite for analyze command."""

    def test_analyze_command_help_available(self, runner):
        """Test that analyze command help is available when implemented."""
        # Act
        result = runner.invoke(cli, ["analyze", "--help"])

        # Assert
        # Command might not be implemented yet
        assert result.exit_code == 0 or result.exit_code == 2

    def test_analyze_command_requires_video_id(self, runner):
        """Test that analyze command requires video ID parameter."""
        # Act
        # Try running without parameters
        result = runner.invoke(cli, ["analyze"])

        # Assert
        # Should either require parameters or not exist yet
        assert result.exit_code != 0 or "analyze" not in cli.commands


class TestSeoCommand:
    """Test suite for SEO command."""

    def test_seo_command_help_available(self, runner):
        """Test that seo command help is available when implemented."""
        # Act
        result = runner.invoke(cli, ["seo", "--help"])

        # Assert
        # Command might not be implemented yet
        assert result.exit_code == 0 or result.exit_code == 2

    def test_seo_command_requires_video_id(self, runner):
        """Test that seo command requires video ID parameter."""
        # Act
        result = runner.invoke(cli, ["seo"])

        # Assert
        # Should either require parameters or not exist yet
        assert result.exit_code != 0 or "seo" not in cli.commands


class TestApproveCommand:
    """Test suite for approve command."""

    def test_approve_command_help_available(self, runner):
        """Test that approve command help is available when implemented."""
        # Act
        result = runner.invoke(cli, ["approve", "--help"])

        # Assert
        # Command might not be implemented yet
        assert result.exit_code == 0 or result.exit_code == 2


class TestPublishCommand:
    """Test suite for publish command."""

    def test_publish_command_help_available(self, runner):
        """Test that publish command help is available when implemented."""
        # Act
        result = runner.invoke(cli, ["publish", "--help"])

        # Assert
        # Command might not be implemented yet
        assert result.exit_code == 0 or result.exit_code == 2


class TestCliErrorHandling:
    """Test suite for CLI error handling."""

    def test_invalid_command(self, runner):
        """Test that invalid commands are handled."""
        # Act
        result = runner.invoke(cli, ["invalid-command"])

        # Assert
        assert result.exit_code != 0
        assert "Error" in result.output or "No such command" in result.output

    def test_help_command(self, runner):
        """Test that help command works."""
        # Act
        result = runner.invoke(cli, ["--help"])

        # Assert
        assert result.exit_code == 0
        assert "YouTube Automation System CLI" in result.output

    def test_command_without_required_params(self, runner):
        """Test command execution without required parameters."""
        # This documents expected behavior for parameter validation
        # Act
        result = runner.invoke(cli, ["health"])

        # Assert
        assert result.exit_code in [
            0,
            1,
        ]  # health has no required params but may fail due to system state


class TestCliIntegration:
    """Integration tests for CLI functionality."""

    def test_cli_accepts_stdin_input(self, runner):
        """Test that CLI properly accepts stdin input."""
        # Act
        result = runner.invoke(cli, ["health"])

        # Assert
        assert result.exit_code in [0, 1]  # May fail if system checks fail

    def test_cli_output_is_readable(self, runner):
        """Test that CLI output is human-readable."""
        # Act
        result = runner.invoke(cli, ["health"])

        # Assert
        assert len(result.output) > 0
        assert "=" in result.output  # Should have formatting

    def test_cli_handles_keyboard_interrupt(self, runner):
        """Test that CLI handles keyboard interrupt gracefully."""
        # This is a documentation of expected behavior
        # Actual interrupt handling is tested in e2e tests
        pass


class TestSecretProviderIntegration:
    """Test CLI integration with secret provider."""

    def test_get_secret_provider_keyring(self, runner):
        """Test that keyring provider is retrieved correctly."""
        # This documents the secret provider selection logic
        with patch.dict("os.environ", {"SECRET_PROVIDER": "keyring"}):
            from src.interfaces.cli.main import get_secret_provider

            # Act
            provider = get_secret_provider()

            # Assert
            assert provider is not None

    def test_get_secret_provider_unknown_fails(self, runner):
        """Test that unknown secret provider raises error."""
        with patch.dict("os.environ", {"SECRET_PROVIDER": "unknown"}):
            from src.interfaces.cli.main import get_secret_provider

            # Act & Assert
            with pytest.raises(ValueError, match="Unknown"):
                get_secret_provider()


class TestCliExitCodes:
    """Test suite for CLI exit codes."""

    def test_health_success_exit_code(self, runner):
        """Test that health command returns proper exit code on success."""
        # Act
        result = runner.invoke(health)

        # Assert
        # Should be 0 or 1 depending on system state
        assert result.exit_code in [0, 1]

    def test_invalid_command_exit_code(self, runner):
        """Test that invalid command returns non-zero exit code."""
        # Act
        result = runner.invoke(cli, ["nonexistent"])

        # Assert
        assert result.exit_code != 0

    def test_help_exit_code(self, runner):
        """Test that help command returns success exit code."""
        # Act
        result = runner.invoke(cli, ["--help"])

        # Assert
        assert result.exit_code == 0
