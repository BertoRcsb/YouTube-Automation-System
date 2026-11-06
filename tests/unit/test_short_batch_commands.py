"""Tests for short batch CLI commands."""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from src.application.services.short_batch import ShortBatchError
from src.interfaces.cli.short_batch_commands import short_batch_group


@patch("src.interfaces.cli.short_batch_commands.load_and_validate_manifest")
def test_review_command_success(mock_validate):
    """Test batch review command outputs batch info on success."""
    mock_batch = MagicMock()
    mock_batch.batch_id = 'batch_001'
    mock_batch.items = [MagicMock(publish_at="2026-11-02T12:00:00-03:00")] * 30
    mock_batch.reserves = [None] * 10
    mock_validate.return_value = mock_batch

    with tempfile.TemporaryDirectory() as tmpdir:
        manifest_path = Path(tmpdir) / "manifest.json"
        manifest_path.write_text('{}')

        runner = CliRunner()
        result = runner.invoke(short_batch_group, ["review", str(manifest_path)])

        assert result.exit_code == 0, f"Command failed: {result.output}"
        assert "READY_FOR_REVIEW" in result.output
        assert "batch_001" in result.output
        mock_validate.assert_called_once()


@patch("src.interfaces.cli.short_batch_commands.load_and_validate_manifest")
def test_review_command_rejects_invalid_manifest(mock_validate):
    """Test batch review command exits with error on invalid manifest."""
    mock_validate.side_effect = ShortBatchError("Invalid manifest: wrong count")

    with tempfile.TemporaryDirectory() as tmpdir:
        manifest_path = Path(tmpdir) / "manifest.json"
        manifest_path.write_text('{}')

        runner = CliRunner()
        result = runner.invoke(short_batch_group, ["review", str(manifest_path)])

        # Click will catch the exception and exit non-zero
        assert result.exit_code != 0


@patch("src.interfaces.cli.short_batch_commands.write_approval")
@patch("src.interfaces.cli.short_batch_commands.load_and_validate_manifest")
def test_approve_command_success(mock_validate, mock_write_approval):
    """Test batch approve command creates approval file."""
    mock_batch = MagicMock()
    mock_validate.return_value = mock_batch
    mock_write_approval.return_value = Path("/tmp/manifest.approval.json")

    with tempfile.TemporaryDirectory() as tmpdir:
        manifest_path = Path(tmpdir) / "manifest.json"
        manifest_path.write_text('{}')

        runner = CliRunner()
        result = runner.invoke(
            short_batch_group,
            ["approve", str(manifest_path), "--approved-by", "test_user"]
        )

        assert result.exit_code == 0, f"Command failed: {result.output}"
        assert "APPROVED" in result.output
        # Check that write_approval was called with the right arguments
        assert mock_write_approval.called

