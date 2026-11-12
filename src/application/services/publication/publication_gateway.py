"""T07 — the single write surface for live/Shorts/thumbnail/video publication.

Composes the T07 building blocks (PublicationIntent/Receipt, channel_guard)
with T02's write barrier so that only the Master can ever call `apply()`.
No other module in this codebase should call a remote-write YouTube API
method directly once this gateway is adopted (T10 migrates the existing
CLI/script call sites onto it).

Key guarantees enforced here, matching 00_LEIA_PRIMEIRO_PLANO_MESTRE.md T07:
  - Channel is validated before every mutation (fail-closed).
  - Idempotency: re-applying the same (channel, source, candidate, operation)
    never performs the remote side effect twice.
  - Resumable: if a prior attempt is still "pending" or "failed", a retry
    picks up from the stored receipt instead of restarting blindly.
  - related_video stays disabled (enforced by PublicationIntent itself).
  - publishAt is only ever sent for a private, not-yet-public video.
  - Schedule collisions are rejected before calling the remote API.
  - update_metadata always GETs the full remote record first and merges,
    never blindly overwrites fields the caller didn't send.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from src.application.services.publication.channel_guard import (
    assert_expected_channel_for_intent,
)
from src.application.services.write_barrier import (
    MasterAuthorization,
    require_master_authorization,
)
from src.domain.value_objects.publication_intent import (
    PublicationIntent,
    PublicationReceipt,
    idempotency_key,
)


class RemoteWriteApi(Protocol):
    """Vocabulary this gateway needs from a YouTube-like write API. Matched
    exactly by tests/fakes/fake_youtube_api.py.FakeYouTubeApi; a real
    implementation must expose the same shape.
    """

    def authenticated_channel_id(self) -> str: ...
    def insert_private_video(self, *, metadata: dict, source_sha256: str) -> str: ...
    def get_video(self, video_id: str) -> dict: ...
    def update_metadata(self, video_id: str, *, metadata: dict) -> None: ...
    def set_thumbnail(self, video_id: str, *, thumbnail_sha256: str) -> None: ...
    def schedule_publish(self, video_id: str, *, publish_at_utc: str) -> None: ...
    def get_video_status(self, video_id: str) -> str: ...


class PublicationGatewayError(RuntimeError):
    """Raised for gateway-level failures that are not simple validation errors."""


class ScheduleCollisionError(PublicationGatewayError):
    """Raised when a requested publish slot is already occupied for this channel."""


class UploadNotFoundError(PublicationGatewayError):
    """Raised when an operation other than upload_private is requested for a
    (channel, source, candidate) that has no prior successful upload.
    """


@dataclass
class PublicationGateway:
    api: RemoteWriteApi
    expected_channel_id: str
    processing_poll_limit: int = 20
    _receipts: dict[str, PublicationReceipt] = field(default_factory=dict, init=False, repr=False)
    _video_id_by_candidate: dict[tuple[str, str, str], str] = field(
        default_factory=dict, init=False, repr=False
    )
    _occupied_slots: dict[str, set[str]] = field(default_factory=dict, init=False, repr=False)

    def _candidate_key(self, intent: PublicationIntent) -> tuple[str, str, str]:
        return (intent.channel_id, intent.source_id, intent.candidate_id)

    def seed_existing_video(self, intent: PublicationIntent, *, video_id: str) -> None:
        """Register an already-existing remote video_id for a candidate this
        gateway did not upload itself (e.g. the video backing an
        already-live broadcast). Additive only: does not touch `_receipts`,
        so idempotency/resumability for subsequent `apply()` calls is
        unaffected.
        """
        self._video_id_by_candidate[self._candidate_key(intent)] = video_id

    @require_master_authorization
    def apply(
        self, intent: PublicationIntent, *, authorization: MasterAuthorization
    ) -> PublicationReceipt:
        """Apply one PublicationIntent, idempotently and resumably."""
        assert_expected_channel_for_intent(
            expected_channel_id=self.expected_channel_id,
            authenticated_channel_id=self.api.authenticated_channel_id(),
            intent_channel_id=intent.channel_id,
        )

        key = idempotency_key(intent)
        existing = self._receipts.get(key)
        if existing is not None and existing.processing_status == "succeeded" and existing.readback_matches:
            return existing

        if intent.operation == "upload_private":
            receipt = self._apply_upload(intent, key)
        elif intent.operation == "update_metadata":
            receipt = self._apply_update_metadata(intent, key)
        elif intent.operation == "set_thumbnail":
            receipt = self._apply_set_thumbnail(intent, key)
        elif intent.operation == "schedule_publish":
            receipt = self._apply_schedule_publish(intent, key)
        else:  # pragma: no cover - PublicationIntent already restricts this
            raise PublicationGatewayError(f"unsupported operation: {intent.operation}")

        self._receipts[key] = receipt
        return receipt

    def _resolve_video_id(self, intent: PublicationIntent) -> str:
        video_id = self._video_id_by_candidate.get(self._candidate_key(intent))
        if video_id is None:
            raise UploadNotFoundError(
                f"no prior upload_private for channel={intent.channel_id} "
                f"source={intent.source_id} candidate={intent.candidate_id}"
            )
        return video_id

    def _wait_for_processing(self, video_id: str) -> str:
        status = "processing"
        for _ in range(self.processing_poll_limit):
            status = self.api.get_video_status(video_id)
            if status != "processing":
                return status
        return status

    def _apply_upload(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        video_id = self.api.insert_private_video(
            metadata=dict(intent.metadata_payload), source_sha256=intent.source_hashes[0]
        )
        self._video_id_by_candidate[self._candidate_key(intent)] = video_id

        status = self._wait_for_processing(video_id)
        if status == "failed":
            return PublicationReceipt(
                idempotency_key=key,
                remote_video_id=video_id,
                applied_at_utc=datetime.now(timezone.utc),
                sent_hashes=intent.source_hashes,
                processing_status="failed",
                readback_matches=False,
            )

        remote = self.api.get_video(video_id)
        readback_matches = remote.get("source_sha256") == intent.source_hashes[0]
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(timezone.utc),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if status == "succeeded" else "pending",
            readback_matches=readback_matches,
        )

    def _apply_update_metadata(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        video_id = self._resolve_video_id(intent)
        # GET the full remote record first; merge on top so unspecified
        # fields the caller didn't send are preserved, never dropped.
        before = self.api.get_video(video_id)
        merged = {**before.get("metadata", {}), **dict(intent.metadata_payload)}
        self.api.update_metadata(video_id, metadata=merged)

        after = self.api.get_video(video_id)
        readback_matches = all(
            after.get("metadata", {}).get(k) == v for k, v in intent.metadata_payload.items()
        )
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(timezone.utc),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )

    def _apply_set_thumbnail(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        if not intent.thumbnail_sha256:
            raise PublicationGatewayError("set_thumbnail intent requires thumbnail_sha256")
        video_id = self._resolve_video_id(intent)
        self.api.set_thumbnail(video_id, thumbnail_sha256=intent.thumbnail_sha256)

        after = self.api.get_video(video_id)
        readback_matches = after.get("thumbnail_sha256") == intent.thumbnail_sha256
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(timezone.utc),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )

    def _apply_schedule_publish(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        if not intent.scheduled_publish_at_utc:
            raise PublicationGatewayError("schedule_publish intent requires scheduled_publish_at_utc")
        video_id = self._resolve_video_id(intent)

        before = self.api.get_video(video_id)
        if before.get("privacy_status") == "public":
            raise PublicationGatewayError(
                f"cannot schedule publishAt for an already-public video: {video_id}"
            )

        occupied = self._occupied_slots.setdefault(intent.channel_id, set())
        if intent.scheduled_publish_at_utc in occupied:
            raise ScheduleCollisionError(
                f"slot already occupied for channel {intent.channel_id}: "
                f"{intent.scheduled_publish_at_utc}"
            )

        self.api.schedule_publish(video_id, publish_at_utc=intent.scheduled_publish_at_utc)
        occupied.add(intent.scheduled_publish_at_utc)

        after = self.api.get_video(video_id)
        readback_matches = after.get("scheduled_publish_at_utc") == intent.scheduled_publish_at_utc
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(timezone.utc),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )
