"""Pre-existing test doubles, retained only for legacy unit regression."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from src.application.services.authority.order_ledger import OrderLedger
from src.domain.value_objects.owner_order import OwnerOrder
from src.infrastructure.video.synthetic_video_generator import generate_test_video
from src.interfaces.cli.pipeline_commands import PipelineRunStore


def make_synthetic_video(tmp_path: Path, *, duration_seconds: float = 18.0) -> Path:
    path = tmp_path / "synthetic.mp4"
    generate_test_video(
        str(path), duration_seconds=duration_seconds, width=1280, height=720, fps=30
    )
    return path


def register_fake_publication_order(run_id: str, order_id: str) -> str:
    """Register a local OwnerOrder bound to an approved E2E release manifest."""
    store = PipelineRunStore(run_id)
    package_path = Path(str(store.get("release_manifest_path"))).resolve()
    order = OwnerOrder(
        channel_id="UCfake",
        target=run_id,
        operations=frozenset({"publish", "metadata", "thumbnail", "set_privacy"}),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={"e2e": "fixture"},
        issued_at=datetime.now(UTC),
    )
    OrderLedger().register(
        order_id,
        order,
        package_path=str(package_path),
        payload_sha256=hashlib.sha256(package_path.read_bytes()).hexdigest(),
    )
    return order_id


@dataclass
class FakeSearchRequest:
    items: list[dict[str, Any]]

    def execute(self) -> dict[str, Any]:
        return {"items": self.items}


@dataclass
class FakeVideosRequest:
    items: list[dict[str, Any]]

    def execute(self) -> dict[str, Any]:
        return {"items": self.items}


@dataclass
class FakeSearchResource:
    items: list[dict[str, Any]]

    def list(self, **_kwargs: Any) -> FakeSearchRequest:
        return FakeSearchRequest(self.items)


@dataclass
class FakeVideosResource:
    items: list[dict[str, Any]]

    def list(self, **_kwargs: Any) -> FakeVideosRequest:
        return FakeVideosRequest(self.items)


@dataclass
class FakeService:
    search_items: list[dict[str, Any]]
    trending_items: list[dict[str, Any]]

    def search(self) -> FakeSearchResource:
        return FakeSearchResource(self.search_items)

    def videos(self) -> FakeVideosResource:
        return FakeVideosResource(self.trending_items)


@dataclass
class FakeYouTubeClient:
    credentials: Any
    search_items: list[dict[str, Any]] = field(default_factory=list)
    trending_items: list[dict[str, Any]] = field(default_factory=list)
    channel_name: str = "E2E Channel"
    events: list[str] = field(default_factory=list)
    processing_status: str = "succeeded"
    processing_sequence: list[str] | None = None
    metadata_mismatch: bool = False
    thumbnail_verify_fail: bool = False
    public_readback_fail: bool = False
    rollback_fail: bool = False
    insufficient_credits: bool = False
    uploaded_path: str | None = None

    def __post_init__(self) -> None:
        self.service = FakeService(self.search_items, self.trending_items)
        self._videos: dict[str, dict[str, Any]] = {}
        self._counter = 0

    async def get_authenticated_channel(self):
        return SimpleNamespace(
            youtube_channel_id="UCfake",
            name=self.channel_name,
            description="E2E",
            subscriber_count=1234,
            video_count=len(self._videos),
            view_count=9999,
            uploads_playlist_id="UUfake",
        )

    async def list_channel_videos(self, uploads_playlist_id: str):
        videos = [
            SimpleNamespace(
                youtube_video_id=video_id,
                title=data["snippet"]["title"],
                description=data["snippet"].get("description"),
                privacy_status=data["status"]["privacyStatus"],
                view_count=int(data.get("statistics", {}).get("viewCount", 0) or 0),
                like_count=int(data.get("statistics", {}).get("likeCount", 0) or 0),
                published_at=data.get("snippet", {}).get("publishedAt"),
            )
            for video_id, data in self._videos.items()
        ]
        return videos, 1

    async def enrich_video_metadata(self, video_ids: list[str]):
        enriched = {}
        for video_id in video_ids:
            if video_id in self._videos:
                data = self._videos[video_id]
                enriched[video_id] = SimpleNamespace(
                    youtube_video_id=video_id,
                    title=data["snippet"]["title"],
                    description=data["snippet"].get("description"),
                    privacy_status=data["status"]["privacyStatus"],
                    category_id=data["snippet"].get("categoryId"),
                    view_count=int(data.get("statistics", {}).get("viewCount", 0) or 0),
                    like_count=int(data.get("statistics", {}).get("likeCount", 0) or 0),
                    published_at=data.get("snippet", {}).get("publishedAt"),
                )
        return enriched

    async def upload_video(
        self,
        file_path: str,
        title: str,
        description: str,
        tags: list[str],
        category_id: str = "20",
        privacy_status: str = "private",
    ) -> str:
        self.events.append("upload_private")
        self.uploaded_path = file_path
        self._counter += 1
        video_id = f"fake_{self._counter:04d}"
        self._videos[video_id] = {
            "id": video_id,
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": category_id,
            },
            "status": {
                "privacyStatus": privacy_status,
                "uploadStatus": "processed",
            },
            "processingDetails": {
                "processingStatus": self.processing_status,
            },
            "statistics": {"viewCount": "0", "likeCount": "0", "commentCount": "0"},
            "thumbnails": {},
        }
        return video_id

    async def get_video_details(self, video_id: str) -> dict[str, Any]:
        data = self._videos[video_id]
        if self.metadata_mismatch:
            return {
                "video_id": video_id,
                "title": f"{data['snippet']['title']} [mismatch]",
                "description": data["snippet"].get("description"),
                "tags": data["snippet"].get("tags"),
                "category_id": data["snippet"].get("categoryId"),
                "published_at": data["snippet"].get("publishedAt"),
                "privacy_status": data["status"]["privacyStatus"],
                "thumbnails": data.get("thumbnails", {}),
            }
        return {
            "video_id": video_id,
            "title": data["snippet"]["title"],
            "description": data["snippet"].get("description"),
            "tags": data["snippet"].get("tags"),
            "category_id": data["snippet"].get("categoryId"),
            "published_at": data["snippet"].get("publishedAt"),
            "privacy_status": data["status"]["privacyStatus"],
            "thumbnails": data.get("thumbnails", {}),
        }

    async def update_video_metadata(
        self, video_id: str, title: str, description: str, tags: list[str]
    ) -> dict[str, Any]:
        self.events.append("apply_metadata")
        self._videos[video_id]["snippet"].update(
            {"title": title, "description": description, "tags": tags}
        )
        return dict(self._videos[video_id])

    async def set_thumbnail(self, video_id: str, image_path: str) -> dict[str, Any]:
        self.events.append("apply_thumbnail")
        if not self.thumbnail_verify_fail:
            self._videos[video_id]["thumbnails"]["custom"] = {
                "url": f"https://fake/{video_id}/custom.jpg"
            }
        return {"etag": "fake"}

    async def update_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        self.events.append("set_public" if privacy_status == "public" else "set_private")
        if privacy_status == "private" and self.rollback_fail:
            raise RuntimeError("rollback failed")
        self._videos[video_id]["status"]["privacyStatus"] = privacy_status
        return dict(self._videos[video_id])

    async def get_video_status(self, video_id: str) -> dict[str, Any]:
        self.events.append("processing_check")
        processing_status = self.processing_status
        if self.processing_sequence:
            processing_status = self.processing_sequence.pop(0)
        privacy_status = self._videos[video_id]["status"]["privacyStatus"]
        if self.public_readback_fail and privacy_status == "public":
            privacy_status = "private"
        return {
            "privacy_status": privacy_status,
            "upload_status": self._videos[video_id]["status"]["uploadStatus"],
            "processing_status": processing_status,
            "failure_reason": None,
        }

    def set_processing_sequence(self, sequence: list[str]) -> None:
        self.processing_sequence = list(sequence)
