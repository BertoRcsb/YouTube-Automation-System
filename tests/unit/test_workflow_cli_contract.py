from pathlib import Path

from click.testing import CliRunner

from src.interfaces.cli.main import cli


def test_validate_spec_command_uses_versioned_dag():
    result = CliRunner().invoke(cli, ["workflow-validate-spec"])
    assert result.exit_code == 0, result.output
    assert "youtube_max_v1" in result.output
    assert "spec_hash" in result.output


def test_simulation_command_is_local_only():
    result = CliRunner().invoke(cli, ["workflow-simulate", "--duration-ms", "60000"])
    assert result.exit_code == 0, result.output
    assert "READY_FOR_REVIEW" in result.output
    assert '"remote_writes": 0' in result.output
