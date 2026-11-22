"""Real `RemoteWriteApi` adapter for `PublicationGateway` (T07).

Bridges the synchronous `RemoteWriteApi` Protocol that
`src.application.services.publication.publication_gateway.PublicationGateway`
depends on to the real, async `YouTubeClient`.

Important, documented limitation: YouTube's API has no concept of a
content-hash for an uploaded video or thumbnail. `source_sha256` and
`thumbnail_sha256` are therefore *locally attested* by this adapter (recorded
in a small JSON side-car file next to the hash we ourselves computed before
the write) rather than independently verified against YouTube. Readback for
`update_metadata` and `schedule_publish` IS a genuine remote verification,
because title/description/tags/privacyStatus/publishAt really do come back
from a GET. This matches the project's own invariant: "nunca registrar
sucesso sem leitura de volta", but a reader must not mistake the hash fields
for a cryptographic remote proof.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.youtube_client import YouTubeClient


@dataclass
class YouTubeRemoteWriteApi:
    """Synchronous `RemoteWriteApi` implementation backed by a real `YouTubeClient`.

    `attestation_path` is a local JSON file this adapter owns exclusively; it
    never leaves the local machine and is never treated as a remote source of
    truth for anything except the hash fields YouTube itself cannot report.
    """

    client: YouTubeClient
    channel_id: str
    attestation_path: Path
    _attestations: dict[str, dict[str, Any]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self.attestation_path = Path(self.attestation_path)
        if self.attestation_path.is_file():
            self._attestations = json.loads(self.attestation_path.read_text(encoding="utf-8"))

    def _save_attestations(self) -> None:
        self.attestation_path.parent.mkdir(parents=True, exist_ok=True)
        self.attestation_path.write_text(
            json.dumps(self._attestations, indent=2, sort_keys=True), encoding="utf-8"
        )

    def authenticated_channel_id(self) -> str:
        return self.channel_id

    def insert_private_video(self, *, metadata: dict, source_sha256: str) -> str:
        file_path = metadata.get("file_path")
        if not file_path:
            raise ValueError("metadata['file_path'] is required to upload a real video")
        video_id = asyncio.run(
            self.client.upload_video(
                file_path,
                str(metadata.get("title", "")),
                str(metadata.get("description", "")),
                list(metadata.get("tags", [])),
                category_id=str(metadata.get("category_id", "20")),
                privacy_status="private",
                default_language=metadata.get("default_language"),
                default_audio_language=metadata.get("default_audio_language"),
            )
        )
        self._attestations[video_id] = {"source_sha256": source_sha256, "thumbnail_sha256": None}
        self._save_attestations()
        return video_id

    def get_video(self, video_id: str) -> dict:
        resource = asyncio.run(self.client.get_video_details(video_id))
        attested = self._attestations.get(video_id, {})
        return {
            "metadata": {
                "title": resource.get("title"),
                "description": resource.get("description"),
                "tags": resource.get("tags") or [],
                "category_id": resource.get("category_id"),
                "default_language": resource.get("default_language"),
                "default_audio_language": resource.get("default_audio_language"),
            },
            "privacy_status": resource.get("privacy_status"),
            "source_sha256": attested.get("source_sha256"),
            "thumbnail_sha256": attested.get("thumbnail_sha256"),
            "thumbnail_remote_urls": sorted(
                value.get("url") for value in (resource.get("thumbnails") or {}).values()
                if value.get("url")
            ),
            "thumbnail_set_remote_urls": attested.get("thumbnail_set_remote_urls", []),
            # schedule verification must come from YouTube readback, never
            # from the local attestation sidecar.
            "scheduled_publish_at_utc": resource.get("scheduled_publish_at_utc"),
        }

    def update_metadata(self, video_id: str, *, metadata: dict) -> None:
        current = asyncio.run(self.client.get_video_details(video_id))
        asyncio.run(
            self.client.update_video_metadata(
                video_id,
                title=str(metadata.get("title", current.get("title") or "")),
                description=str(metadata.get("description", current.get("description") or "")),
                tags=list(metadata.get("tags", current.get("tags") or [])),
                category_id=metadata.get("category_id", current.get("category_id")),
                default_language=metadata.get("default_language", current.get("default_language")),
                default_audio_language=metadata.get(
                    "default_audio_language", current.get("default_audio_language")
                ),
            )
        )

    def set_thumbnail(self, video_id: str, *, thumbnail_sha256: str) -> None:
        image_path = self._attestations.get(video_id, {}).get("_pending_thumbnail_path")
        if not image_path:
            raise ValueError(
                "no thumbnail file path staged for this video_id; call "
                "stage_thumbnail(video_id, image_path) before apply()"
            )
        if hashlib.sha256(Path(image_path).read_bytes()).hexdigest() != thumbnail_sha256:
            raise ValueError("thumbnail file changed before the Gateway uploaded it")
        response = asyncio.run(self.client.set_thumbnail(video_id, image_path))
        record = self._attestations.setdefault(video_id, {"source_sha256": None})
        record["thumbnail_sha256"] = thumbnail_sha256
        record["thumbnail_set_remote_urls"] = sorted(
            value.get("url") for value in response.get("items", []) if value.get("url")
        )
        record.pop("_pending_thumbnail_path", None)
        self._save_attestations()

    def set_privacy(self, video_id: str, *, privacy_status: str) -> None:
        asyncio.run(self.client.update_video_privacy(video_id, privacy_status))

    def add_to_playlist(self, playlist_id: str, video_id: str) -> None:
        asyncio.run(self.client.add_to_playlist(playlist_id, video_id))

    def video_in_playlist(self, playlist_id: str, video_id: str) -> bool:
        return asyncio.run(self.client.video_in_playlist(playlist_id, video_id))

    def schedule_publish(self, video_id: str, *, publish_at_utc: str) -> None:
        asyncio.run(self.client.schedule_video(video_id, publish_at_utc))
        record = self._attestations.setdefault(video_id, {"source_sha256": None})
        record["scheduled_publish_at_utc"] = publish_at_utc
        self._save_attestations()

    def get_video_status(self, video_id: str) -> str:
        status = asyncio.run(self.client.get_video_status(video_id))
        processing_status = status.get("processing_status")
        if processing_status in {"succeeded", "failed"}:
            return processing_status
        return "processing"

    def stage_thumbnail(self, video_id: str, image_path: str) -> None:
        """Stage a path only when invoked by PublicationGateway."""
        record = self._attestations.setdefault(video_id, {"source_sha256": None})
        record["_pending_thumbnail_path"] = str(image_path)
        self._save_attestations()

    def attest_existing_video(self, video_id: str, *, source_sha256: str) -> None:
        """Record the local hash for a video that already exists remotely
        (e.g. the video backing an already-live broadcast), which this
        adapter did not upload itself.
        """
        self._attestations[video_id] = {
            **self._attestations.get(video_id, {}),
            "source_sha256": source_sha256,
        }
        self._save_attestations()
