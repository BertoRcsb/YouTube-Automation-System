from __future__ import annotations

from types import SimpleNamespace

from click.testing import CliRunner

from src.infrastructure.video.ffprobe import FFProbeWrapper
from src.interfaces.cli import main as cli_main
from src.interfaces.cli import pipeline_commands
from src.interfaces.cli.pipeline_commands import ALL_STEPS, PipelineRunStore
from tests.e2e import FakeYouTubeClient, make_synthetic_video, register_fake_publication_order


class FakeVidiqToolClient:
    async def connect(self):
        return None

    async def list_tools(self):
        return ["keyword_research", "similar_videos", "trending_videos"]

    async def close(self):
        return None


class FakeVidiqProvider:
    def __init__(self, client, allow_credits: bool, allow_paid_job_retry: bool = False):
        self.client = client
        self.allow_credits = allow_credits

    async def run_research(self, seeds, region: str = "BR"):
        return {
            "keyword_research": {"result": {"keywords": [{"keyword": seed, "volume": 100} for seed in seeds]}},
            "similar_videos": {"result": {"videos": []}},
            "trending_videos": {"result": {"videos": []}},
        }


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


def test_publish_local_golden_path(tmp_path, monkeypatch):
    source_path = make_synthetic_video(tmp_path)
    fake_client = FakeYouTubeClient(
        credentials=SimpleNamespace(token="fake-token"),
        search_items=[
            {
                "id": {"videoId": "search_1"},
                "snippet": {
                    "title": "Realistic combat highlights",
                    "channelTitle": "ComparableChannel",
                    "publishedAt": "2026-08-01T00:00:00Z",
                    "thumbnails": {"default": {"url": "https://example.invalid/search_1.jpg"}},
                },
            }
        ],
        trending_items=[
            {
                "id": "trend_1",
                "snippet": {
                    "title": "Top tactical gameplay",
                    "channelTitle": "TrendingChannel",
                    "publishedAt": "2026-08-02T00:00:00Z",
                },
                "statistics": {"viewCount": "1234", "likeCount": "98"},
            }
        ],
    )
    _wire_common_fakes(monkeypatch, fake_client)
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setattr(pipeline_commands, "PROCESSING_POLL_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(pipeline_commands, "PROCESSING_POLL_MAX_ATTEMPTS", 3)

    run_id = "e2e-golden"
    runner = CliRunner()
    result = runner.invoke(
        pipeline_commands.publish_local,
        [
            str(source_path),
            "--final-privacy",
            "public",
            "--optimization-level",
            "MAX",
            "--run-id",
            run_id,
        ],
        env={
            "STORAGE_PATH": str(tmp_path / "storage"),
            "AI_PROVIDER": "local",
            "ENABLE_WHISPER": "false",
            "AUTO_PUBLISH": "false",
            "FINAL_PRIVACY": "public",
            "OPTIMIZATION_LEVEL": "MAX",
            "GAME": "Arma Reforger",
        },
        catch_exceptions=False,
    )

    assert result.exit_code == 0, result.output
    approval = runner.invoke(pipeline_commands.approve_run, [run_id], catch_exceptions=False)
    assert approval.exit_code == 0, approval.output
    order_id = register_fake_publication_order(run_id, "e2e-golden-order")
    resumed = runner.invoke(
        pipeline_commands.resume_run, [run_id, "--order-id", order_id], catch_exceptions=False
    )
    assert resumed.exit_code == 0, resumed.output
    store = PipelineRunStore(run_id)
    rendered = tmp_path / "storage" / "rendered" / run_id / "final.mp4"
    thumbnail_dir = tmp_path / "storage" / "thumbnails_generated" / run_id
    thumbnails = sorted(thumbnail_dir.glob("thumb_*.jpg"))
    thumbnail = thumbnails[0] if thumbnails else thumbnail_dir / "thumb_A.jpg"

    assert source_path.exists()
    assert store.step_status("ANALYZE") == "DONE"
    assert store.step_status("EDIT_PLAN") == "DONE"
    assert rendered.exists()
    assert rendered.name == "final.mp4"
    assert rendered != source_path
    assert FFProbeWrapper.probe_video(str(rendered)).duration_seconds > 0
    assert fake_client.events.index("upload_private") < fake_client.events.index("apply_metadata")
    assert fake_client.events.index("apply_metadata") < fake_client.events.index("apply_thumbnail")
    assert fake_client.events.index("processing_check") < fake_client.events.index("set_public")
    assert fake_client.events.count("set_public") >= 1
    assert fake_client.uploaded_path == str(rendered)
    assert thumbnail.exists()
    assert store.step_status("MONITOR_BASELINE") == "DONE"
    assert all(store.step_status(step) in {"DONE", "SKIPPED"} for step in ALL_STEPS)
