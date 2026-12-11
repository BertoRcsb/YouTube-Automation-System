from pathlib import Path

from click.testing import CliRunner

from src.interfaces.cli.main import cli


def test_workflow_start_runs_real_local_preparation(tmp_path: Path):
    media = tmp_path / "input.bin"
    media.write_bytes(b"not media")
    result = CliRunner().invoke(cli, ["workflow-start", str(media)])
    assert result.exit_code != 0
    assert "Invalid data found when processing input" in result.output
