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
import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.infrastructure.youtube.thumbnail_fetch import (
    fetch_official_thumbnail,
    is_official_thumbnail_url,
)
from src.infrastructure.youtube.youtube_client import YouTubeClient

_MAX_THUMBNAIL_PIXELS = 40_000_000
_THUMBNAIL_FETCH_TIMEOUT_SECONDS = 5
_THUMBNAIL_VERIFY_ATTEMPTS = 4
_THUMBNAIL_RETRY_DELAYS = (1.0, 3.0, 6.0)
_THUMBNAIL_DHASH_MAX_DISTANCE = 48
_THUMBNAIL_VERIFY_BUDGET_SECONDS = 20
_THUMBNAIL_VERIFY_MAX_FETCHES = 8
_THUMBNAIL_VERIFY_MAX_TOTAL_BYTES = 20 * 1024 * 1024


def _image_dhash(payload: bytes) -> int:
    from PIL import Image

    from src.infrastructure.imaging.metrics import dhash

    with Image.open(io.BytesIO(payload)) as image:
        width, height = image.size
        if width <= 0 or height <= 0 or width * height > _MAX_THUMBNAIL_PIXELS:
            raise ValueError("thumbnail dimensions exceed the image limit")
        return dhash(image)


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

    def get_channel_branding(self) -> dict:
        return asyncio.run(self.client.get_channel_branding())

    def update_channel_branding(
        self, channel_id: str, *, keywords: list, description: str, default_language: str
    ) -> None:
        """Swap only keywords, description and default language; resend the whole part.

        channels.update replaces the mutable properties of the part it receives, so
        the complete brandingSettings is read first and every other sub-field goes
        back exactly as read. An empty default_language removes that key.
        """
        from src.domain.value_objects.channel_keywords import (
            DESCRIPTION_LIMIT,
            format_keywords,
        )

        if channel_id != self.channel_id:
            raise ValueError("channel_id does not match the authenticated channel")
        if len(description) > DESCRIPTION_LIMIT:
            raise ValueError(f"a descrição do canal passa de {DESCRIPTION_LIMIT} caracteres")
        keyword_text = format_keywords(keywords)
        current = asyncio.run(self.client.get_channel_branding())
        if current.get("channel_id") != channel_id:
            raise ValueError("o canal lido não é o canal autorizado")
        branding = json.loads(json.dumps(current.get("branding_settings") or {}))
        channel = branding.setdefault("channel", {})
        channel["description"] = description
        if keyword_text:
            channel["keywords"] = keyword_text
        else:
            channel.pop("keywords", None)
        if default_language:
            channel["defaultLanguage"] = default_language
        else:
            channel.pop("defaultLanguage", None)
        asyncio.run(self.client.update_channel_branding(channel_id, branding))

    def restore_channel_branding(
        self, channel_id: str, *, keywords_raw: str, description: str, default_language: str
    ) -> None:
        """Rollback path: put back the raw strings read before a write.

        Deliberately skips keyword formatting and the length limits: the values
        are what the channel already had, whatever shape that was.
        """
        if channel_id != self.channel_id:
            raise ValueError("channel_id does not match the authenticated channel")
        current = asyncio.run(self.client.get_channel_branding())
        if current.get("channel_id") != channel_id:
            raise ValueError("o canal lido não é o canal autorizado")
        branding = json.loads(json.dumps(current.get("branding_settings") or {}))
        channel = branding.setdefault("channel", {})
        for key, value in (
            ("description", description),
            ("keywords", keywords_raw),
            ("defaultLanguage", default_language),
        ):
            if value:
                channel[key] = value
            elif key != "description":
                channel.pop(key, None)
            else:
                channel[key] = ""
        asyncio.run(self.client.update_channel_branding(channel_id, branding))

    def insert_private_video(self, *, metadata: dict, source_sha256: str) -> str:
        file_path = metadata.get("file_path")
        if not file_path:
            raise ValueError("metadata['file_path'] is required to upload a real video")
        video_id = asyncio.run(
            self.client.upload_video(
                file_path,
                str(metadata.get("title", "")),
                str(metadata.get("description", "")),
                [metadata["staging_tag"]]
                if metadata.get("staging_tag")
                else list(metadata.get("tags", [])),
                category_id=str(metadata.get("category_id", "20")),
                privacy_status="private",
                default_language=metadata.get("default_language"),
                default_audio_language=metadata.get("default_audio_language"),
            )
        )
        self._attestations[video_id] = {"source_sha256": source_sha256, "thumbnail_sha256": None}
        self._save_attestations()
        return video_id

    def find_private_upload(self, marker: str, source_sha256: str) -> str | None:
        """Reconcile a lost insert response against the authenticated uploads playlist."""

        async def lookup() -> list[str]:
            channel = await self.client.get_authenticated_channel()
            if channel.youtube_channel_id != self.channel_id or not channel.uploads_playlist_id:
                raise ValueError("Unexpected channel while reconciling a private upload")
            rows, _ = await self.client.list_channel_videos(channel.uploads_playlist_id)
            videos = await self.client.enrich_video_metadata([row.youtube_video_id for row in rows])
            return [
                key
                for key, row in videos.items()
                if isinstance(key, str)
                and key
                and row.privacy_status == "private"
                and marker in (row.tags or [])
            ]

        matches = asyncio.run(lookup())
        if len(matches) != 1:
            return None
        self.attest_existing_video(matches[0], source_sha256=source_sha256)
        return matches[0]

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
            "channel_id": resource.get("channel_id"),
            "duration_seconds": resource.get("duration_seconds"),
            "privacy_status": resource.get("privacy_status"),
            "source_sha256": attested.get("source_sha256"),
            "thumbnail_sha256": attested.get("thumbnail_sha256"),
            "thumbnail_remote_urls": sorted(
                value.get("url")
                for value in (resource.get("thumbnails") or {}).values()
                if value.get("url")
            ),
            "thumbnail_set_remote_urls": attested.get("thumbnail_set_remote_urls", []),
            # schedule verification must come from YouTube readback, never
            # from the local attestation sidecar.
            "scheduled_publish_at_utc": resource.get("scheduled_publish_at_utc"),
        }

    def update_metadata(self, video_id: str, *, metadata: dict) -> None:
        current = asyncio.run(self.client.get_video_details(video_id))
        title = str(metadata.get("title", current.get("title") or ""))
        description = str(metadata.get("description", current.get("description") or ""))
        asyncio.run(
            self.client.update_video_metadata(
                video_id,
                title=title,
                description=description,
                tags=list(metadata.get("tags", current.get("tags") or [])),
                category_id=metadata.get("category_id", current.get("category_id")),
                default_language=metadata.get("default_language", current.get("default_language")),
                default_audio_language=metadata.get(
                    "default_audio_language", current.get("default_audio_language")
                ),
            )
        )
        # While a broadcast is live, YouTube binds the displayed title and
        # description to the liveBroadcasts resource, not the video snippet
        # written above. videos.update alone has no visible effect on title/
        # description for an active broadcast (tags and other video-only
        # fields are unaffected and already applied by the call above).
        try:
            broadcasts = asyncio.run(self.client.list_live_broadcasts(broadcast_id=video_id))
        except Exception:
            broadcasts = []
        active = next(
            (
                b
                for b in broadcasts
                if b.get("life_cycle_status") in {"live", "liveStarting", "testing"}
            ),
            None,
        )
        if active is not None:
            asyncio.run(
                self.client.update_live_broadcast_snippet(
                    video_id,
                    title=title,
                    description=description,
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
            variant["url"]
            for item in response.get("items", [])
            for variant in (item, *item.values())
            if isinstance(variant, dict) and variant.get("url")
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
        upload_status = status.get("upload_status")
        if processing_status == "succeeded" and upload_status in {None, "processed"}:
            return "succeeded"
        if (
            processing_status in {"failed", "terminated"}
            or upload_status in {"failed", "rejected", "deleted"}
            or status.get("failure_reason")
        ):
            return "failed"
        return "processing"

    def verify_thumbnail(self, video_id: str, image_path: str) -> bool:
        """Verify the actual CDN image against the reviewed local image.

        Only HTTPS URLs on YouTube's official i*.ytimg.com image hosts are
        fetched. Each response has a strict byte and pixel cap, and retries
        are bounded to handle CDN propagation delay after thumbnails.set.
        No OAuth credentials or cookies are sent to the image host.
        """
        path = Path(image_path)
        try:
            from PIL import Image

            from src.infrastructure.imaging.metrics import dhash, hash_distance

            with Image.open(path) as local_image:
                local_hash = dhash(local_image)
                portrait = local_image.height > local_image.width
        except Exception:
            return False

        deadline = time.monotonic() + _THUMBNAIL_VERIFY_BUDGET_SECONDS
        fetch_count = 0
        downloaded_bytes = 0
        for attempt in range(_THUMBNAIL_VERIFY_ATTEMPTS):
            try:
                details = asyncio.run(self.client.get_video_details(video_id))
                thumbnails = details.get("thumbnails") or {}
                # A vertical (Short) cover only shows up in the Shorts-ratio variant.
                ordered = sorted(
                    thumbnails.items(),
                    key=lambda pair: pair[0] != "shortsAspectRatio" or not portrait,
                )
                urls = list(
                    dict.fromkeys(
                        str(item.get("url"))
                        for _key, item in ordered
                        if isinstance(item, dict)
                        and item.get("url")
                        and is_official_thumbnail_url(str(item["url"]))
                    )
                )
                for url in urls[:2]:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or fetch_count >= _THUMBNAIL_VERIFY_MAX_FETCHES:
                        return False
                    try:
                        payload = fetch_official_thumbnail(
                            url, timeout=min(_THUMBNAIL_FETCH_TIMEOUT_SECONDS, remaining)
                        )
                        fetch_count += 1
                        downloaded_bytes += len(payload)
                        if downloaded_bytes > _THUMBNAIL_VERIFY_MAX_TOTAL_BYTES:
                            return False
                        remote_hash = _image_dhash(payload)
                    except Exception:
                        fetch_count += 1
                        continue
                    if hash_distance(local_hash, remote_hash) <= _THUMBNAIL_DHASH_MAX_DISTANCE:
                        return True
            except Exception:
                # Readback/CDN errors remain a failed verification; bounded
                # retry below gives the upload edge time to converge.
                pass
            if attempt < len(_THUMBNAIL_RETRY_DELAYS):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                time.sleep(min(_THUMBNAIL_RETRY_DELAYS[attempt], remaining))
        return False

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
