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

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from src.application.services.authority.order_ledger import OrderLedger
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
    def set_privacy(self, video_id: str, *, privacy_status: str) -> None: ...
    def add_to_playlist(self, playlist_id: str, video_id: str) -> None: ...
    def video_in_playlist(self, playlist_id: str, video_id: str) -> bool: ...
    def stage_thumbnail(self, video_id: str, image_path: str) -> None: ...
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
    # None only in gateway-mechanics tests that exercise idempotency/resume/
    # collision/readback with a hand-built MasterAuthorization and no real
    # order (tests/unit/test_publication_gateway.py). The one real write
    # path -- src/interfaces/cli/live_session_commands.py -- always supplies
    # a real OrderLedger; a test asserts that at the AST level
    # (tests/unit/test_order_ledger_authority.py).
    order_ledger: OrderLedger | None = None
    receipt_root: Path = field(
        default_factory=lambda: Path(os.getenv("STORAGE_PATH", "storage")) / "publication" / "receipts"
    )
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
        if self.order_ledger is not None:
            # Re-check against the persisted order on every write, not just
            # once per command: this is what makes a fabricated
            # MasterAuthorization (right type, no real order behind it)
            # fail here even if every earlier check in the caller was
            # skipped or wrong.
            record = self.order_ledger.check(
                authorization,
                channel_id=intent.channel_id,
                operation=intent.operation,
                target=intent.candidate_id,
            )
            if intent.owner_order_hash != record["owner_order_hash"]:
                raise PublicationGatewayError("intent owner_order_hash does not match the persisted order")
            if intent.order_id is not None and intent.order_id != record["order_id"]:
                raise PublicationGatewayError("intent order_id does not match the persisted order")
            # Confirm the exact reviewed package remains present and unchanged
            # for every operation, including resumed/idempotent calls.
            self.order_ledger.load_package(record["order_id"])

        key = idempotency_key(intent)
        # Durable receipts belong to the real, ledger-backed write surface.
        # Gateway-mechanics tests intentionally use an in-memory authorization
        # and must not inherit receipts from a previous process in the default
        # storage directory.
        existing = self._receipts.get(key)
        if existing is None and self.order_ledger is not None:
            existing = self._load_receipt(key)
        if existing is not None and existing.processing_status == "succeeded" and existing.readback_matches:
            if intent.operation == "upload_private":
                self._video_id_by_candidate[self._candidate_key(intent)] = existing.remote_video_id
            return existing

        if intent.operation == "upload_private":
            receipt = self._apply_upload(intent, key)
        elif intent.operation == "update_metadata":
            receipt = self._apply_update_metadata(intent, key)
        elif intent.operation == "set_thumbnail":
            thumbnail_path = Path(intent.thumbnail_path or "")
            if not thumbnail_path.is_file():
                raise PublicationGatewayError("set_thumbnail thumbnail_path is not a file")
            actual_hash = hashlib.sha256(thumbnail_path.read_bytes()).hexdigest()
            if actual_hash != intent.thumbnail_sha256:
                raise PublicationGatewayError("thumbnail file changed after the approved intent was built")
            receipt = self._apply_set_thumbnail(intent, key)
        elif intent.operation == "schedule_publish":
            receipt = self._apply_schedule_publish(intent, key)
        elif intent.operation == "set_privacy":
            receipt = self._apply_set_privacy(intent, key)
        elif intent.operation == "add_to_playlist":
            receipt = self._apply_add_to_playlist(intent, key)
        else:  # pragma: no cover - PublicationIntent already restricts this
            raise PublicationGatewayError(f"unsupported operation: {intent.operation}")

        self._receipts[key] = receipt
        if self.order_ledger is not None:
            self._persist_receipt(receipt)
        return receipt

    def _receipt_path(self, key: str) -> Path:
        if not key or any(char not in "0123456789abcdef" for char in key.lower()):
            raise PublicationGatewayError("unsafe receipt idempotency key")
        return self.receipt_root / f"{key}.json"

    def _load_receipt(self, key: str) -> PublicationReceipt | None:
        path = self._receipt_path(key)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("idempotency_key") != key:
                raise ValueError("receipt key mismatch")
            receipt = PublicationReceipt(
                idempotency_key=data["idempotency_key"],
                remote_video_id=data["remote_video_id"],
                applied_at_utc=datetime.fromisoformat(data["applied_at_utc"]),
                sent_hashes=tuple(data.get("sent_hashes", [])),
                processing_status=data["processing_status"],
                readback_matches=data["readback_matches"],
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise PublicationGatewayError(f"stored receipt is invalid: {path.name}") from exc
        return receipt

    def _persist_receipt(self, receipt: PublicationReceipt) -> None:
        path = self._receipt_path(receipt.idempotency_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "idempotency_key": receipt.idempotency_key,
            "remote_video_id": receipt.remote_video_id,
            "applied_at_utc": receipt.applied_at_utc.isoformat(),
            "sent_hashes": list(receipt.sent_hashes),
            "processing_status": receipt.processing_status,
            "readback_matches": receipt.readback_matches,
        }
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
                json.dump(data, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
                temp_path = Path(handle.name)
            temp_path.replace(path)
            dir_fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            if temp_path and temp_path.exists():
                temp_path.unlink()

    def _attempt_path(self, key: str) -> Path:
        return self.receipt_root / f"{key}.attempt.json"

    def _load_attempt(self, key: str) -> dict[str, Any] | None:
        path = self._attempt_path(key)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("idempotency_key") != key:
                raise ValueError("attempt key mismatch")
            return data
        except (OSError, ValueError, TypeError) as exc:
            raise PublicationGatewayError(f"stored attempt is invalid: {path.name}") from exc

    def _persist_attempt(self, key: str, data: dict[str, Any]) -> None:
        path = self._attempt_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
                json.dump(data, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
                temp = Path(handle.name)
            temp.replace(path)
        finally:
            if temp and temp.exists():
                temp.unlink()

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
        attempt = self._load_attempt(key) if self.order_ledger is not None else None
        if attempt:
            if (
                attempt.get("order_id") != intent.order_id
                or attempt.get("channel_id") != intent.channel_id
                or attempt.get("source_hashes") != list(intent.source_hashes)
            ):
                raise PublicationGatewayError("stored upload attempt does not match the approved intent")
            if attempt.get("state") == "started" and not attempt.get("remote_video_id"):
                raise PublicationGatewayError(
                    "upload attempt outcome is ambiguous and has no remote ID; reconcile before retrying"
                )
            if attempt.get("remote_video_id"):
                video_id = str(attempt["remote_video_id"])
                self._video_id_by_candidate[self._candidate_key(intent)] = video_id
            else:
                video_id = ""
        else:
            video_id = ""
        if not video_id:
            if self.order_ledger is not None:
                self._persist_attempt(key, {
                    "idempotency_key": key,
                    "order_id": intent.order_id,
                    "channel_id": intent.channel_id,
                    "source_hashes": list(intent.source_hashes),
                    "state": "started",
                    "started_at_utc": datetime.now(UTC).isoformat(),
                })
            video_id = self.api.insert_private_video(
                metadata=dict(intent.metadata_payload), source_sha256=intent.source_hashes[0]
            )
            self._video_id_by_candidate[self._candidate_key(intent)] = video_id
            if self.order_ledger is not None:
                self._persist_attempt(key, {
                    "idempotency_key": key,
                    "order_id": intent.order_id,
                    "channel_id": intent.channel_id,
                    "source_hashes": list(intent.source_hashes),
                    "state": "uploaded",
                    "remote_video_id": video_id,
                    "started_at_utc": (attempt or {}).get("started_at_utc"),
                    "uploaded_at_utc": datetime.now(UTC).isoformat(),
                })

        status = self._wait_for_processing(video_id)
        if status == "failed":
            return PublicationReceipt(
                idempotency_key=key,
                remote_video_id=video_id,
                applied_at_utc=datetime.now(UTC),
                sent_hashes=intent.source_hashes,
                processing_status="failed",
                readback_matches=False,
            )

        remote = self.api.get_video(video_id)
        readback_matches = (
            remote.get("source_sha256") == intent.source_hashes[0]
            and remote.get("privacy_status") == "private"
            and (remote.get("channel_id") in {None, intent.channel_id})
        )
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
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
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )

    def _apply_set_thumbnail(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        if not intent.thumbnail_sha256:
            raise PublicationGatewayError("set_thumbnail intent requires thumbnail_sha256")
        video_id = self._resolve_video_id(intent)
        before = self.api.get_video(video_id)
        prior_set_urls = set(before.get("thumbnail_set_remote_urls", []))
        current_urls = set(before.get("thumbnail_remote_urls", []))
        if (
            before.get("thumbnail_sha256") == intent.thumbnail_sha256
            and prior_set_urls
            and prior_set_urls.issubset(current_urls)
        ):
            return PublicationReceipt(
                idempotency_key=key,
                remote_video_id=video_id,
                applied_at_utc=datetime.now(UTC),
                sent_hashes=intent.source_hashes,
                processing_status="succeeded",
                readback_matches=True,
            )
        self.api.stage_thumbnail(video_id, intent.thumbnail_path or "")
        self.api.set_thumbnail(video_id, thumbnail_sha256=intent.thumbnail_sha256)

        after = self.api.get_video(video_id)
        set_urls = set(after.get("thumbnail_set_remote_urls", []))
        current_urls = set(after.get("thumbnail_remote_urls", []))
        # The Data API does not expose a content digest. Confirm the thumbnail
        # response's remote URLs are present in a subsequent video readback;
        # the SHA remains a local record of which reviewed file was sent.
        readback_matches = bool(set_urls) and set_urls.issubset(current_urls)
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )

    def _apply_set_privacy(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        video_id = self._resolve_video_id(intent)
        before = self.api.get_video(video_id)
        if before.get("privacy_status") == intent.privacy_status:
            matches = True
        else:
            self.api.set_privacy(video_id, privacy_status=intent.privacy_status)
            matches = self.api.get_video(video_id).get("privacy_status") == intent.privacy_status
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if matches else "failed",
            readback_matches=matches,
        )

    def _apply_add_to_playlist(self, intent: PublicationIntent, key: str) -> PublicationReceipt:
        video_id = self._resolve_video_id(intent)
        playlist_id = intent.playlist_id
        if not playlist_id:
            raise PublicationGatewayError("add_to_playlist intent requires playlist_id")
        matches = self.api.video_in_playlist(playlist_id, video_id)
        if not matches:
            self.api.add_to_playlist(playlist_id, video_id)
            matches = self.api.video_in_playlist(playlist_id, video_id)
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if matches else "failed",
            readback_matches=matches,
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
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )
