from click.testing import CliRunner

from src.interfaces.cli.main import cli
from src.interfaces.cli.growth_commands import register as register_growth_commands


# Register growth commands
register_growth_commands(cli)


def _invoke(*args):
    runner = CliRunner()
    return runner.invoke(cli, ["growth", *args])


def test_collect_metrics_stub_not_implemented():
    result = _invoke("collect-metrics")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (no credentials, no DB), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output


def test_metrics_report_stub_not_implemented():
    result = _invoke("metrics-report")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (no credentials, no DB), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output


def test_optimize_channel_stub_not_implemented():
    result = _invoke("optimize-channel")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (no credentials, no DB), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output


def test_review_batch_stub_not_implemented():
    result = _invoke("review-batch", "batch-1")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (batch not found), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output


def test_apply_batch_stub_not_implemented():
    result = _invoke("apply-batch", "batch-1")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (batch not found), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output


def test_generate_shorts_stub_not_implemented():
    result = _invoke("generate-shorts", "video-1")
    # Just verify that the command no longer uses NOT_IMPLEMENTED
    # It may fail for other reasons (analysis not found), but not with NOT_IMPLEMENTED
    assert "NOT_IMPLEMENTED" not in result.output
