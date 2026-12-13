from __future__ import annotations

from types import SimpleNamespace

from click.testing import CliRunner

from src.interfaces.cli import main as cli_main
from src.interfaces.cli import pipeline_commands
from src.interfaces.cli.pipeline_commands import PipelineRunStore
from tests.e2e import FakeYouTubeClient, make_synthetic_video, register_fake_publication_order


class FakeVidiqToolClient:
    async def connect(self):
        return None

    async def list_tools(self):
        return ["keyword_research"]

    async def close(self):
        return None


class FakeVidiqProvider:
    def __init__(self, client, allow_credits: bool, allow_paid_job_retry: bool = False):
        self.client = client
        self.allow_credits = allow_credits
        self.calls = []

    async def run_research(self, seeds, region: str = "BR"):
        self.calls.append((tuple(seeds), region))
        return {"keyword_research": {"result": {"keywords": []}}}


async def _fake_authenticated_service(self):
    return SimpleNamespace(token="fake-token")


def _wire_common_fakes(monkeypatch, fake_client: FakeYouTubeClient):
    monkeypatch.setattr(cli_main, "_has_write_scope", lambda _credentials: True)
    monkeypatch.setattr(
        "src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient.get_authenticated_service",
        _fake_authenticated_service,
    )
    monkeypatch.setattr("src.infrastructure.youtube.youtube_client.YouTubeClient", lambda credentials: fake_client)
    monkeypatch.setattr("src.interfaces.cli.main.YouTubeClient", lambda credentials: fake_client)
    monkeypatch.setattr("src.interfaces.cli.vidiq_commands.build_vidiq_client", lambda **kwargs: FakeVidiqToolClient())
    monkeypatch.setattr(
        "src.interfaces.cli.vidiq_commands.build_vidiq_provider",
        lambda client, allow_credits, allow_paid_job_retry=False: FakeVidiqProvider(
            client, allow_credits, allow_paid_job_retry
        ),
    )


def _invoke_publish_local(tmp_path, monkeypatch, fake_client, run_id: str, *, max_attempts: int = 2):
    _wire_common_fakes(monkeypatch, fake_client)
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setattr(pipeline_commands, "PROCESSING_POLL_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(pipeline_commands, "PROCESSING_POLL_MAX_ATTEMPTS", max_attempts)
    source_path = make_synthetic_video(tmp_path)
    result = CliRunner().invoke(
        pipeline_commands.publish_local,
        [str(source_path), "--final-privacy", "public", "--optimization-level", "MAX", "--run-id", run_id],
        env={
            "STORAGE_PATH": str(tmp_path / "storage"),
            "AI_PROVIDER": "local",
            "ENABLE_WHISPER": "false",
            "AUTO_PUBLISH": "false",
            "FINAL_PRIVACY": "public",
            "OPTIMIZATION_LEVEL": "MAX",
            "GAME": "Arma Reforger",
        },
    )
    if result.exit_code == 0:
        approval = CliRunner().invoke(pipeline_commands.approve_run, [run_id])
        if approval.exit_code != 0:
            return source_path, approval
        order_id = register_fake_publication_order(run_id, f"{run_id}-order")
        result = CliRunner().invoke(pipeline_commands.resume_run, [run_id, "--order-id", order_id])
    return source_path, result


def test_processing_failed_blocks_public(tmp_path, monkeypatch):
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"), processing_status="failed")
    source_path, result = _invoke_publish_local(tmp_path, monkeypatch, fake_client, "e2e-processing-failed")
    assert source_path.exists()
    assert result.exit_code == 0, result.output
    assert "set_public" not in fake_client.events
    assert fake_client.uploaded_path is not None


def test_processing_timeout_blocks_public(tmp_path, monkeypatch):
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))
    fake_client.set_processing_sequence(["processing", "processing"])
    source_path, result = _invoke_publish_local(
        tmp_path,
        monkeypatch,
        fake_client,
        "e2e-processing-timeout",
        max_attempts=1,
    )
    assert source_path.exists()
    assert result.exit_code == 0, result.output
    assert "set_public" not in fake_client.events
    assert fake_client.uploaded_path is not None


def test_metadata_mismatch_blocks_public(tmp_path, monkeypatch):
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"), metadata_mismatch=True)
    _, result = _invoke_publish_local(tmp_path, monkeypatch, fake_client, "e2e-metadata-mismatch")
    assert result.exit_code != 0
    assert "set_public" not in fake_client.events


def test_thumbnail_verify_fail_blocks_public(tmp_path, monkeypatch):
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"), thumbnail_verify_fail=True)
    _, result = _invoke_publish_local(tmp_path, monkeypatch, fake_client, "e2e-thumbnail-fail")
    assert result.exit_code != 0
    assert "set_public" not in fake_client.events


def test_public_readback_fail_rolls_back(tmp_path, monkeypatch):
    # These tests exercise the remote publish/rollback machinery; the
    # publication SCORE_GATE has its own dedicated tests, so disable it here.
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "0")
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"), public_readback_fail=True)
    _, result = _invoke_publish_local(tmp_path, monkeypatch, fake_client, "e2e-readback-fail")
    assert result.exit_code != 0
    assert "set_public" in fake_client.events
    assert "set_private" in fake_client.events


def test_rollback_fail_marks_failed(tmp_path, monkeypatch):
    # These tests exercise the remote publish/rollback machinery; the
    # publication SCORE_GATE has its own dedicated tests, so disable it here.
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "0")
    fake_client = FakeYouTubeClient(
        credentials=SimpleNamespace(token="fake-token"),
        public_readback_fail=True,
        rollback_fail=True,
    )
    _, result = _invoke_publish_local(tmp_path, monkeypatch, fake_client, "e2e-rollback-fail")
    assert result.exit_code != 0
    assert "set_public" in fake_client.events
    assert "set_private" in fake_client.events
    assert PipelineRunStore("e2e-rollback-fail").step_status("ROLLBACK_PRIVATE") == "FAILED"


def test_vidiq_unavailable_degrades(tmp_path, monkeypatch):
    # These tests exercise the remote publish/rollback machinery; the
    # publication SCORE_GATE has its own dedicated tests, so disable it here.
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "0")
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))
    _wire_common_fakes(monkeypatch, fake_client)
    monkeypatch.setattr(
        "src.interfaces.cli.vidiq_commands.build_vidiq_client",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("vidiq unavailable")),
    )
    source_path = make_synthetic_video(tmp_path)
    result = CliRunner().invoke(
        pipeline_commands.publish_local,
        [str(source_path), "--final-privacy", "public", "--optimization-level", "MAX", "--run-id", "e2e-vidiq-unavailable"],
        env={
            "STORAGE_PATH": str(tmp_path / "storage"),
            "AI_PROVIDER": "local",
            "ENABLE_WHISPER": "false",
            "AUTO_PUBLISH": "false",
            "FINAL_PRIVACY": "public",
            "OPTIMIZATION_LEVEL": "MAX",
            "GAME": "Arma Reforger",
            "SKIP_VIDIQ": "false",
        },
    )
    if result.exit_code == 0:
        command_env = {"STORAGE_PATH": str(tmp_path / "storage")}
        assert CliRunner().invoke(
            pipeline_commands.approve_run,
            ["e2e-vidiq-unavailable"],
            env=command_env,
        ).exit_code == 0
        order_id = register_fake_publication_order("e2e-vidiq-unavailable", "e2e-vidiq-unavailable-order")
        result = CliRunner().invoke(
            pipeline_commands.resume_run,
            ["e2e-vidiq-unavailable", "--order-id", order_id],
            env=command_env,
        )
    assert result.exit_code == 0, result.output
    assert "set_public" in fake_client.events


def test_vidiq_insufficient_credits_degrades(tmp_path, monkeypatch):
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))
    _wire_common_fakes(monkeypatch, fake_client)
    fake_provider = FakeVidiqProvider(None, allow_credits=False)
    monkeypatch.setattr(
        "src.interfaces.cli.vidiq_commands.build_vidiq_provider",
        lambda client, allow_credits, allow_paid_job_retry=False: fake_provider,
    )
    source_path = make_synthetic_video(tmp_path)
    result = CliRunner().invoke(
        pipeline_commands.publish_local,
        [str(source_path), "--final-privacy", "public", "--optimization-level", "MAX", "--run-id", "e2e-vidiq-credits"],
        env={
            "STORAGE_PATH": str(tmp_path / "storage"),
            "AI_PROVIDER": "local",
            "ENABLE_WHISPER": "false",
            "AUTO_PUBLISH": "false",
            "FINAL_PRIVACY": "public",
            "OPTIMIZATION_LEVEL": "MAX",
            "GAME": "Arma Reforger",
            "SKIP_VIDIQ": "false",
        },
    )
    if result.exit_code == 0:
        command_env = {"STORAGE_PATH": str(tmp_path / "storage")}
        assert CliRunner().invoke(
            pipeline_commands.approve_run,
            ["e2e-vidiq-credits"],
            env=command_env,
        ).exit_code == 0
        order_id = register_fake_publication_order("e2e-vidiq-credits", "e2e-vidiq-credits-order")
        result = CliRunner().invoke(
            pipeline_commands.resume_run,
            ["e2e-vidiq-credits", "--order-id", order_id],
            env=command_env,
        )
    assert result.exit_code == 0, result.output
    assert fake_client.events.count("upload_private") == 1
