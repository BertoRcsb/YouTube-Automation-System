from click.testing import CliRunner

from src.interfaces.cli.main import cli


def test_local_status_reads_saved_run(tmp_path):
    result = CliRunner().invoke(
        cli,
        [
            "workflow-simulate",
            "--duration-ms",
            "1000",
            "--run-id",
            "r1",
            "--store-root",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0, result.output
    status = CliRunner().invoke(cli, ["workflow-local-status", "r1", "--store-root", str(tmp_path)])
    assert status.exit_code == 0, status.output
    assert "READY_FOR_REVIEW" in status.output
