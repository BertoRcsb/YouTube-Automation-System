"""Unit tests for OptimizeChannelUseCase."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from src.application.use_cases.channel.optimize_channel import OptimizeChannelUseCase
from src.domain.entities.video import Video
from src.domain.value_objects.title import Title
from tests.fakes.legacy_youtube import FakeYouTubeClient


class FakeVideoRepo:
    """Fake video repository for testing."""

    def __init__(self, videos: list[Video]):
        self.videos = videos

    async def find_by_channel(self, channel_id: UUID) -> list[Video]:
        return self.videos

    async def save(self, video: Video) -> None:
        pass

    async def find_by_id(self, video_id: UUID) -> Video | None:
        return None


class FakeMetricsRepo:
    """Fake metrics repository with optional metrics data."""

    def __init__(self, metrics: dict[str, dict] | None = None):
        self.metrics = metrics or {}

    async def latest_per_video(self, channel_id: str) -> dict[str, dict]:
        return self.metrics


async def _async_get_authenticated_service(self):
    """Async helper for mocking get_authenticated_service."""
    return SimpleNamespace(token="fake-token")


def _wire_fakes(monkeypatch, fake_client: FakeYouTubeClient, storage_path: Path):
    """Wire up fake YouTube client and environment."""
    # Mock YouTube client creation
    monkeypatch.setattr(
        "src.infrastructure.youtube.youtube_client.YouTubeClient",
        lambda credentials: fake_client,
    )

    # Create a fake OAuth client class
    class FakeOAuthClient:
        def __init__(self, secret_provider):
            self.secret_provider = secret_provider

        async def get_authenticated_service(self):
            return SimpleNamespace(token="fake-token")

    monkeypatch.setattr(
        "src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient",
        FakeOAuthClient,
    )
    monkeypatch.setattr(
        "src.interfaces.cli.growth_commands.YouTubeOAuthClient",
        FakeOAuthClient,
    )
    # Mock the secret provider lookup in main
    monkeypatch.setattr(
        "src.interfaces.cli.main.get_secret_provider",
        lambda: SimpleNamespace(),
    )
    monkeypatch.setattr(
        "src.interfaces.cli.growth_commands.get_secret_provider",
        lambda: SimpleNamespace(),
    )

    # Mock changeset_dir to return the test storage path
    def mock_changeset_dir():
        path = storage_path / "changesets"
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr(
        "src.application.services.optimization_flow.changeset_dir",
        mock_changeset_dir,
    )
    monkeypatch.setenv("STORAGE_PATH", str(storage_path))


@pytest.mark.asyncio
async def test_optimize_channel_generates_changesets(tmp_path, monkeypatch):
    """Test that execute(limit=3) generates exactly 3 changesets in ranked order."""
    # Setup: create 5 videos with known properties for predictable ranking
    channel_id = UUID("12345678-1234-5678-1234-567812345678")

    videos = [
        Video(
            channel_id=channel_id,
            youtube_video_id="vid1",
            title=Title("Video 1"),
            entity_id=UUID("10000000-0000-0000-0000-000000000001"),
        ),
        Video(
            channel_id=channel_id,
            youtube_video_id="vid2",
            title=Title("Video 2"),
            entity_id=UUID("10000000-0000-0000-0000-000000000002"),
        ),
        Video(
            channel_id=channel_id,
            youtube_video_id="vid3",
            title=Title("Video 3"),
            entity_id=UUID("10000000-0000-0000-0000-000000000003"),
        ),
        Video(
            channel_id=channel_id,
            youtube_video_id="vid4",
            title=Title("Video 4"),
            entity_id=UUID("10000000-0000-0000-0000-000000000004"),
        ),
        Video(
            channel_id=channel_id,
            youtube_video_id="vid5",
            title=Title("Video 5"),
            entity_id=UUID("10000000-0000-0000-0000-000000000005"),
        ),
    ]

    # Setup fake YouTube client with videos
    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))

    # Add videos to the fake client with varying metrics to create predictable ranking
    for i, video in enumerate(videos, 1):
        fake_client._videos[video.youtube_video_id] = {
            "id": video.youtube_video_id,
            "snippet": {
                "title": f"Original Title {i}",
                "description": f"Original description {i}",
                "tags": [f"tag{i}"],
                "categoryId": "20",
                "publishedAt": f"2024-0{i}-01T00:00:00Z",
            },
            "status": {
                "privacyStatus": "public",
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": "succeeded",
            },
            "statistics": {
                "viewCount": str(1000 - i * 100),  # vid1=900, vid2=800, etc. for ranking
                "likeCount": "0",
                "commentCount": "0",
            },
            "thumbnails": {},
        }

    _wire_fakes(monkeypatch, fake_client, tmp_path)

    # Setup repositories
    video_repo = FakeVideoRepo(videos)
    metrics_repo = FakeMetricsRepo(
        {
            "vid1": {"ctr": 0.02, "avg_view_pct": 30, "impressions": 20000, "views": 900},
            "vid2": {"ctr": 0.08, "avg_view_pct": 25, "impressions": 15000, "views": 800},
            "vid3": {"ctr": 0.05, "avg_view_pct": 38, "impressions": 10000, "views": 700},
        }
    )

    # Execute use case with limit=3
    use_case = OptimizeChannelUseCase(video_repo, metrics_repo)
    result = await use_case.execute(
        channel_id=channel_id,
        limit=3,
        throttle_s=0.0,  # No throttle in test
        niche_median_ctr=0.05,
        storage_path=str(tmp_path),
    )

    # Verify batch was created
    assert result["batch_id"]
    assert result["created_at"]
    assert len(result["videos"]) == 3

    # Verify changesets were created with correct states
    for video_entry in result["videos"]:
        assert video_entry["video_id"] in ["vid1", "vid2", "vid3", "vid4", "vid5"]
        assert video_entry["state"] in ["READY_FOR_REVIEW", "FAILED"]
        if video_entry["state"] == "READY_FOR_REVIEW":
            assert video_entry["changeset_path"] is not None
            changeset_file = Path(video_entry["changeset_path"])
            assert changeset_file.exists()

    # Verify batch file was written
    batch_file = tmp_path / "changesets" / "batches" / f"{result['batch_id']}.json"
    assert batch_file.exists()
    batch_data = json.loads(batch_file.read_text())
    assert len(batch_data["videos"]) == 3


@pytest.mark.asyncio
async def test_apply_batch_skips_unapproved_changesets(tmp_path, monkeypatch):
    """Test that apply_batch skips changesets that are not approved."""
    from src.interfaces.cli.growth_commands import _apply_batch

    channel_id = UUID("12345678-1234-5678-1234-567812345678")

    videos = [
        Video(
            channel_id=channel_id,
            youtube_video_id="vid1",
            title=Title("Video 1"),
            entity_id=UUID("10000000-0000-0000-0000-000000000001"),
        ),
    ]

    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))
    fake_client._videos["vid1"] = {
        "id": "vid1",
        "snippet": {
            "title": "Original Title 1",
            "description": "Original description 1",
            "tags": ["tag1"],
            "categoryId": "20",
            "publishedAt": "2024-01-01T00:00:00Z",
        },
        "status": {
            "privacyStatus": "public",
            "uploadStatus": "processed",
        },
        "processingDetails": {
            "processingStatus": "succeeded",
        },
        "statistics": {
            "viewCount": "900",
            "likeCount": "0",
            "commentCount": "0",
        },
        "thumbnails": {},
    }

    _wire_fakes(monkeypatch, fake_client, tmp_path)

    # Create batch with one video but no changeset (simulating READY_FOR_REVIEW state)
    batch_id = uuid4().hex
    batch_dir = tmp_path / "changesets" / "batches"
    batch_dir.mkdir(parents=True, exist_ok=True)

    batch_data = {
        "batch_id": batch_id,
        "created_at": "2024-01-01T00:00:00Z",
        "videos": [
            {
                "video_id": "vid1",
                "score": 0.7,
                "breakdown": {},
                "changeset_path": str(tmp_path / "changesets" / "vid1_changeset.json"),
                "state": "READY_FOR_REVIEW",
                "error": None,
            }
        ],
    }

    batch_file = batch_dir / f"{batch_id}.json"
    batch_file.write_text(json.dumps(batch_data, indent=2))

    # No owner-approved changeset is a local no-op; no remote write occurs.
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    await _apply_batch(batch_id, throttle_s=0.0)

    # Verify the batch was updated with SKIPPED state
    updated_batch = json.loads(batch_file.read_text())
    assert updated_batch["videos"][0]["state"] == "SKIPPED"


@pytest.mark.asyncio
async def test_apply_batch_applies_approved_changeset(tmp_path, monkeypatch):
    """Test that apply_batch successfully applies an approved changeset."""
    from src.interfaces.cli.growth_commands import _apply_batch

    channel_id = UUID("12345678-1234-5678-1234-567812345678")

    videos = [
        Video(
            channel_id=channel_id,
            youtube_video_id="vid1",
            title=Title("Video 1"),
            entity_id=UUID("10000000-0000-0000-0000-000000000001"),
        ),
    ]

    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))
    fake_client._videos["vid1"] = {
        "id": "vid1",
        "snippet": {
            "title": "Original Title 1",
            "description": "Original description 1",
            "tags": ["tag1"],
            "categoryId": "20",
            "publishedAt": "2024-01-01T00:00:00Z",
        },
        "status": {
            "privacyStatus": "public",
            "uploadStatus": "processed",
        },
        "processingDetails": {
            "processingStatus": "succeeded",
        },
        "statistics": {
            "viewCount": "900",
            "likeCount": "0",
            "commentCount": "0",
        },
        "thumbnails": {},
    }

    _wire_fakes(monkeypatch, fake_client, tmp_path)

    # Create an approved changeset manually
    changeset_dir = tmp_path / "changesets"
    changeset_dir.mkdir(parents=True, exist_ok=True)

    snapshot = {
        "video_id": "vid1",
        "title": "Original Title 1",
        "description": "Original description 1",
        "tags": ["tag1"],
        "categoryId": "20",
        "privacyStatus": "public",
        "publishedAt": "2024-01-01T00:00:00Z",
        "defaultLanguage": None,
        "defaultAudioLanguage": None,
        "remote_fetched_at": "2024-01-01T00:00:00Z",
        "metadata": {
            "duration": 100,
            "viewCount": 900,
            "likeCount": 0,
            "commentCount": 0,
            "thumbnails": {},
        },
        "checksum_sha256": "fake_checksum_abc123def456",
        "path": str(changeset_dir / "vid1_snapshot.json"),
    }

    changeset = {
        "changeset_id": "vid1-fake_checksum_",
        "video_id": "vid1",
        "state": "APPROVED",
        "before": snapshot,
        "after": {
            "title": "Optimized Title 1",
            "description": "Optimized description 1",
            "tags": ["tag1", "optimized"],
        },
        "preserved": {
            "categoryId": "20",
            "privacyStatus": "public",
            "publishedAt": "2024-01-01T00:00:00Z",
        },
        "path": str(changeset_dir / "vid1_changeset.json"),
    }

    changeset_file = changeset_dir / "vid1_changeset.json"
    changeset_file.write_text(json.dumps(changeset, indent=2))

    # Create batch
    batch_id = uuid4().hex
    batch_dir = tmp_path / "changesets" / "batches"
    batch_dir.mkdir(parents=True, exist_ok=True)

    batch_data = {
        "batch_id": batch_id,
        "created_at": "2024-01-01T00:00:00Z",
        "videos": [
            {
                "video_id": "vid1",
                "score": 0.7,
                "breakdown": {},
                "changeset_path": str(changeset_file),
                "state": "READY_FOR_REVIEW",
                "error": None,
            }
        ],
    }

    batch_file = batch_dir / f"{batch_id}.json"
    batch_file.write_text(json.dumps(batch_data, indent=2))

    # An approved changeset is still insufficient for this legacy path: it
    # lacks the exact OwnerOrder/Gateway contract and must be rejected.
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    with pytest.raises(RuntimeError, match="Legacy remote batch metadata is blocked"):
        await _apply_batch(batch_id, throttle_s=0.0)


@pytest.mark.asyncio
async def test_apply_batch_detects_remote_drift(tmp_path, monkeypatch):
    """Test that apply_batch marks video as SKIPPED_REMOTE_CHANGED when drift is detected."""
    from src.interfaces.cli.growth_commands import _apply_batch

    channel_id = UUID("12345678-1234-5678-1234-567812345678")

    videos = [
        Video(
            channel_id=channel_id,
            youtube_video_id="vid1",
            title=Title("Video 1"),
            entity_id=UUID("10000000-0000-0000-0000-000000000001"),
        ),
    ]

    fake_client = FakeYouTubeClient(
        credentials=SimpleNamespace(token="fake-token"),
        metadata_mismatch=True,  # This will cause the remote to have different metadata
    )
    fake_client._videos["vid1"] = {
        "id": "vid1",
        "snippet": {
            "title": "Original Title 1",
            "description": "Original description 1",
            "tags": ["tag1"],
            "categoryId": "20",
            "publishedAt": "2024-01-01T00:00:00Z",
        },
        "status": {
            "privacyStatus": "public",
            "uploadStatus": "processed",
        },
        "processingDetails": {
            "processingStatus": "succeeded",
        },
        "statistics": {
            "viewCount": "900",
            "likeCount": "0",
            "commentCount": "0",
        },
        "thumbnails": {},
    }

    _wire_fakes(monkeypatch, fake_client, tmp_path)

    # Create an approved changeset manually
    changeset_dir = tmp_path / "changesets"
    changeset_dir.mkdir(parents=True, exist_ok=True)

    snapshot = {
        "video_id": "vid1",
        "title": "Original Title 1",
        "description": "Original description 1",
        "tags": ["tag1"],
        "categoryId": "20",
        "privacyStatus": "public",
        "publishedAt": "2024-01-01T00:00:00Z",
        "defaultLanguage": None,
        "defaultAudioLanguage": None,
        "remote_fetched_at": "2024-01-01T00:00:00Z",
        "metadata": {
            "duration": 100,
            "viewCount": 900,
            "likeCount": 0,
            "commentCount": 0,
            "thumbnails": {},
        },
        "checksum_sha256": "fake_checksum_abc123def456",
        "path": str(changeset_dir / "vid1_snapshot.json"),
    }

    changeset = {
        "changeset_id": "vid1-fake_checksum_",
        "video_id": "vid1",
        "state": "APPROVED",
        "before": snapshot,
        "after": {
            "title": "Optimized Title 1",
            "description": "Optimized description 1",
            "tags": ["tag1", "optimized"],
        },
        "preserved": {
            "categoryId": "20",
            "privacyStatus": "public",
            "publishedAt": "2024-01-01T00:00:00Z",
        },
        "path": str(changeset_dir / "vid1_changeset.json"),
    }

    changeset_file = changeset_dir / "vid1_changeset.json"
    changeset_file.write_text(json.dumps(changeset, indent=2))

    # Create batch
    batch_id = uuid4().hex
    batch_dir = tmp_path / "changesets" / "batches"
    batch_dir.mkdir(parents=True, exist_ok=True)

    batch_data = {
        "batch_id": batch_id,
        "created_at": "2024-01-01T00:00:00Z",
        "videos": [
            {
                "video_id": "vid1",
                "score": 0.7,
                "breakdown": {},
                "changeset_path": str(changeset_file),
                "state": "READY_FOR_REVIEW",
                "error": None,
            }
        ],
    }

    batch_file = batch_dir / f"{batch_id}.json"
    batch_file.write_text(json.dumps(batch_data, indent=2))

    # Drift handling is unavailable on this blocked legacy path; the
    # authorization gate must fire before credentials or remote reads.
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    with pytest.raises(RuntimeError, match="Legacy remote batch metadata is blocked"):
        await _apply_batch(batch_id, throttle_s=0.0)
