from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .universal_contracts import ReleaseManifest


def _hash(value: Any) -> str:
    """Hash artifact bytes when the artifact is a file, otherwise its canonical value.

    A release must bind the actual media bytes. Hashing a descriptor containing a path,
    size and duration is not sufficient because the bytes can change in place.
    """
    if isinstance(value, (str, Path)):
        path = Path(value)
        if path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()
    encoded = json.dumps(value, default=str, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ReleaseBuilder:
    spec_hash: str

    def build(
        self,
        release_id: str,
        artifacts: dict[str, Any],
        *,
        run_id: str | None = None,
        category_id: str = "20",
        language: str | None = None,
        audio_language: str | None = None,
        privacy_status: str = "private",
        publish_at: str | None = None,
        source_video_id: str | None = None,
        content_type: str = "video",
    ) -> ReleaseManifest:
        required = ("video", "metadata", "thumbnail", "timeline", "evidence")
        missing = [name for name in required if name not in artifacts]
        if missing:
            raise ValueError(f"release artifacts missing: {', '.join(missing)}")
        artifact_paths = {
            name: str(value)
            for name, value in artifacts.items()
            if name in required and isinstance(value, (str, Path)) and Path(value).is_file()
        }
        return ReleaseManifest(
            release_id=release_id,
            spec_hash=self.spec_hash,
            video_hash=_hash(artifacts["video"]),
            metadata_hash=_hash(artifacts["metadata"]),
            thumbnail_hash=_hash(artifacts["thumbnail"]),
            timeline_hash=_hash(artifacts["timeline"]),
            evidence_hash=_hash(artifacts["evidence"]),
            artifact_paths=artifact_paths,
            run_id=run_id,
            category_id=category_id,
            language=language,
            audio_language=audio_language,
            privacy_status=privacy_status,
            publish_at=publish_at,
            source_video_id=source_video_id,
            content_type=content_type,
        )

    def verify(self, release: ReleaseManifest, artifacts: dict[str, Any]) -> bool:
        if not release.immutable or release.spec_hash != self.spec_hash:
            return False
        return (
            self.build(
                release.release_id,
                artifacts,
                run_id=release.run_id,
                category_id=release.category_id,
                language=release.language,
                audio_language=release.audio_language,
                privacy_status=release.privacy_status,
                publish_at=release.publish_at,
                source_video_id=release.source_video_id,
                content_type=release.content_type,
            )
            == release
        )


class DryRunViolationError(RuntimeError):
    pass


# Backwards-compatible public exception alias.
DryRunViolation = DryRunViolationError


@dataclass(frozen=True)
class DryRunGuard:
    enabled: bool = True

    def assert_remote_write_allowed(self) -> None:
        if self.enabled:
            raise DryRunViolation("remote write is forbidden during dry-run")
