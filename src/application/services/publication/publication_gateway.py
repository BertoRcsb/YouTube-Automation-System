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
import re
import tempfile
import time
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
from src.domain.value_objects.channel_keywords import DESCRIPTION_LIMIT, format_keywords
from src.domain.value_objects.publication_intent import (
    PublicationIntent,
    PublicationReceipt,
    idempotency_key,
)
from src.infrastructure import file_locks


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
    # update_channel_branding only (spec 007 T18):
    def get_channel_branding(self) -> dict: ...
    def update_channel_branding(
        self, channel_id: str, *, keywords: list, description: str, default_language: str
    ) -> None: ...
    def restore_channel_branding(
        self, channel_id: str, *, keywords_raw: str, description: str, default_language: str
    ) -> None: ...


def _raw_channel_keywords(before: dict) -> str:
    """The channel keywords string exactly as stored, for a lossless rollback."""
    raw = before.get("keywords_raw")
    if raw is None:
        channel = (before.get("branding_settings") or {}).get("channel") or {}
        raw = channel.get("keywords")
    return str(raw or "")


class PublicationGatewayError(RuntimeError):
    """Raised for gateway-level failures that are not simple validation errors."""


def reviewed_upload_attempt(receipt_root: Path, intent: PublicationIntent) -> dict[str, Any] | None:
    """Validate persisted reviewed-upload identity without instantiating a remote adapter.

    Legacy gateway history remains unchanged. A reviewed order may resume
    only its own unambiguous attempt; it can never adopt an earlier order.
    """
    from dataclasses import replace

    if intent.operation != "upload_private" or not str(intent.order_id).startswith("short-review-"):
        raise PublicationGatewayError("reviewed private upload intent required")
    stable = hashlib.sha256(
        json.dumps((intent.channel_id, intent.source_id, intent.candidate_id)).encode()
    ).hexdigest()
    matching: list[dict[str, Any]] = []
    for path in receipt_root.glob("*.attempt.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            key = path.name.removesuffix(".attempt.json")
            if not isinstance(row, dict) or row.get("idempotency_key") != key:
                raise ValueError("attempt identity mismatch")
            historical_key = idempotency_key(replace(intent, order_id=row.get("order_id")))
        except (OSError, ValueError, TypeError) as exc:
            raise PublicationGatewayError(
                "stored upload attempt invalid; reconciliation required"
            ) from exc
        if key in (stable, historical_key):
            matching.append(row)
    if len(matching) > 1:
        raise PublicationGatewayError("multiple reviewed upload attempts require reconciliation")
    attempt = matching[0] if matching else None
    if attempt is not None:
        remote_id = attempt.get("remote_video_id")
        if (
            attempt.get("order_id") != intent.order_id
            or attempt.get("channel_id") != intent.channel_id
            or attempt.get("source_hashes") != list(intent.source_hashes)
            or attempt.get("state") != "uploaded"
            or not isinstance(remote_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{11}", remote_id)
        ):
            raise PublicationGatewayError(
                "reviewed upload attempt belongs to another order or is ambiguous"
            )
    for key in {stable, idempotency_key(intent)}:
        receipt_path = receipt_root / f"{key}.json"
        if receipt_path.exists():
            try:
                receipt = json.loads(receipt_path.read_bytes())
                valid = (
                    attempt is not None
                    and receipt["idempotency_key"] == key
                    and receipt["remote_video_id"] == attempt["remote_video_id"]
                    and receipt["sent_hashes"] == list(intent.source_hashes)
                )
            except (OSError, ValueError, KeyError, TypeError):
                valid = False
            if not valid:
                raise PublicationGatewayError(
                    "reviewed upload receipt identity requires reconciliation"
                )
    return attempt


class ScheduleCollisionError(PublicationGatewayError):
    """Raised when a requested publish slot is already occupied for this channel."""


class UploadNotFoundError(PublicationGatewayError):
    """Raised when an operation other than upload_private is requested for a
    (channel, source, candidate) that has no prior successful upload.
    """


def _thumbnail_urls_match(set_urls: set, current_urls: set) -> bool:
    """Compare thumbnails.set's response URLs against videos.list's readback
    URLs by path, ignoring query strings.

    `videos.list` always appends a `?v=<cache-bust>` query parameter to every
    thumbnail URL; `thumbnails.set` never does. Comparing the two verbatim
    means a correct, verified thumbnail write can never satisfy a subset
    check -- the path is identical, only YouTube's own cache-busting query
    differs. URL equality does not prove image contents; real adapters also
    implement ``verify_thumbnail`` for perceptual image readback.
    """
    from urllib.parse import urlsplit

    def strip_query(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"

    stripped_current = {strip_query(url) for url in current_urls}
    return bool(set_urls) and all(strip_query(url) in stripped_current for url in set_urls)


def _verify_thumbnail_content(
    api: object, video_id: str, image_path: str, *, attempts: int
) -> bool:
    verifier = getattr(api, "verify_thumbnail", None)
    if not callable(verifier):
        return False
    for attempt in range(max(1, attempts)):
        try:
            if verifier(video_id, image_path) is True:
                return True
        except Exception:
            pass  # Fail closed; a bounded retry can bridge CDN propagation.
        if attempt + 1 < max(1, attempts):
            time.sleep(0.25 * (attempt + 1))
    return False


def _metadata_readback_matches(
    api: RemoteWriteApi, video_id: str, expected: dict, *, attempts: int
) -> bool:
    """Poll the metadata readback until every expected field matches."""
    total = max(1, attempts)
    for attempt in range(total):
        after = api.get_video(video_id)
        remote = after.get("metadata", {})
        if all(_readback_field_matches(remote.get(k), v) for k, v in expected.items()):
            return True
        if attempt + 1 < total:
            time.sleep(0.5 * (attempt + 1))
    return False


def _readback_field_matches(remote: object, sent: object) -> bool:
    """Compare one field against its remote readback, absorbing only the
    normalizations YouTube itself performs on an otherwise faithful write.

    YouTube trims trailing whitespace from the description and returns `tags`
    sorted alphabetically rather than in the order they were sent. Comparing
    those two shapes byte-for-byte reports a correct write as a failure. Every
    other difference -- a missing tag, an extra tag, changed text -- still
    fails, so this narrows false negatives without weakening the gate.
    """
    if isinstance(sent, str) and isinstance(remote, str):
        return remote.rstrip() == sent.rstrip()
    if isinstance(sent, (list, tuple)) and isinstance(remote, (list, tuple)):
        if len(remote) != len(sent):
            return False
        return sorted(str(x) for x in remote) == sorted(str(x) for x in sent)
    return remote == sent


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
        default_factory=lambda: (
            Path(os.getenv("STORAGE_PATH", "storage")) / "publication" / "receipts"
        )
    )
    thumbnail_verify_attempts: int = 3
    # A live broadcast serves title/description readback from a cache that
    # trails the write by seconds, so a single immediate comparison reports a
    # correct write as a failure. The gate still demands a verified match;
    # these attempts only give propagation time before concluding.
    metadata_verify_attempts: int = 4
    # Channel reads can lag by minutes after a write, so the channel readback is patient.
    channel_verify_attempts: int = 12
    require_thumbnail_content: bool = False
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
        if intent.operation == "upload_private" and str(intent.order_id).startswith(
            "short-review-"
        ):
            reviewed_upload_attempt(self.receipt_root, intent)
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
                raise PublicationGatewayError(
                    "intent owner_order_hash does not match the persisted order"
                )
            if intent.order_id is not None and intent.order_id != record["order_id"]:
                raise PublicationGatewayError("intent order_id does not match the persisted order")
            # Confirm the exact reviewed package remains present and unchanged
            # for every operation, including resumed/idempotent calls.
            self.order_ledger.load_package(record["order_id"])

        key = idempotency_key(intent)
        if intent.operation == "update_channel_branding":
            # The identity of a channel write is only the channel, so the reviewed
            # payload joins the key: a new package must never be taken for an old one.
            payload = json.dumps(dict(intent.metadata_payload), sort_keys=True, ensure_ascii=False)
            key = hashlib.sha256(f"{key}|{payload}".encode()).hexdigest()
        # Durable receipts belong to the real, ledger-backed write surface.
        # Gateway-mechanics tests intentionally use an in-memory authorization
        # and must not inherit receipts from a previous process in the default
        # storage directory.
        existing = self._receipts.get(key)
        if existing is None and self.order_ledger is not None:
            existing = self._load_receipt(key)
        if (
            existing is not None
            and existing.processing_status == "succeeded"
            and existing.readback_matches
        ):
            if intent.operation == "upload_private":
                self._video_id_by_candidate[self._candidate_key(intent)] = existing.remote_video_id
            return existing

        if intent.operation == "upload_private":
            if self.order_ledger is None:
                receipt = self._apply_upload(intent, key)
            else:
                stable_key = hashlib.sha256(
                    json.dumps(self._candidate_key(intent)).encode()
                ).hexdigest()
                self.receipt_root.mkdir(parents=True, exist_ok=True)
                with (
                    (self.receipt_root / f"{stable_key}.lock").open("a") as lock,
                    file_locks.locked(lock),
                ):
                    receipt = self._apply_upload(intent, stable_key)
        elif intent.operation == "update_metadata":
            receipt = self._apply_update_metadata(intent, key)
        elif intent.operation == "set_thumbnail":
            thumbnail_path = Path(intent.thumbnail_path or "")
            if not thumbnail_path.is_file():
                raise PublicationGatewayError("set_thumbnail thumbnail_path is not a file")
            actual_hash = hashlib.sha256(thumbnail_path.read_bytes()).hexdigest()
            if actual_hash != intent.thumbnail_sha256:
                raise PublicationGatewayError(
                    "thumbnail file changed after the approved intent was built"
                )
            receipt = self._apply_set_thumbnail(intent, key)
        elif intent.operation == "schedule_publish":
            receipt = self._apply_schedule_publish(intent, key)
        elif intent.operation == "set_privacy":
            receipt = self._apply_set_privacy(intent, key)
        elif intent.operation == "add_to_playlist":
            receipt = self._apply_add_to_playlist(intent, key)
        elif intent.operation == "update_channel_branding":
            receipt = self._apply_update_channel_branding(intent, key)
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
                target_kind=data.get("target_kind", "video"),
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
        if receipt.target_kind != "video":
            data["target_kind"] = receipt.target_kind
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as handle:
                json.dump(data, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
                temp_path = Path(handle.name)
            temp_path.replace(path)
            # Windows cannot open/fdatasync a directory through os.open.
            # File fsync and atomic replace above are required on every platform.
            # Do not swallow failures of the POSIX directory durability step.
            if os.name == "posix":
                dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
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
            if not isinstance(data, dict) or data.get("idempotency_key") != key:
                raise ValueError("attempt key mismatch")
            return data
        except (OSError, ValueError, TypeError) as exc:
            raise PublicationGatewayError(f"stored attempt is invalid: {path.name}") from exc

    def _persist_attempt(self, key: str, data: dict[str, Any]) -> None:
        path = self._attempt_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as handle:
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
        reviewed = str(intent.order_id).startswith("short-review-")
        attempt = (
            reviewed_upload_attempt(self.receipt_root, intent)
            if reviewed
            else self._load_attempt(key)
            if self.order_ledger is not None
            else None
        )
        if not reviewed and self.order_ledger is not None and attempt is None:
            from dataclasses import replace

            historical = []
            for path in self.receipt_root.glob("*.attempt.json"):
                record = self._load_attempt(path.name.removesuffix(".attempt.json"))
                if record and record.get("idempotency_key") == idempotency_key(
                    replace(intent, order_id=record.get("order_id"))
                ):
                    historical.append(record)
            if len(historical) > 1:
                raise PublicationGatewayError(
                    "multiple historical uploads; reconcile remote IDs before retrying"
                )
            if historical:
                attempt = historical[0]
        if attempt:
            if attempt.get("channel_id") != intent.channel_id or attempt.get(
                "source_hashes"
            ) != list(intent.source_hashes):
                raise PublicationGatewayError(
                    "stored upload attempt does not match the approved intent"
                )
            if attempt.get("state") == "started" and not attempt.get("remote_video_id"):
                reconcile = getattr(self.api, "find_private_upload", None)
                marker = attempt.get("staging_tag")
                recovered = (
                    reconcile(marker, intent.source_hashes[0]) if marker and reconcile else None
                )
                if not recovered:
                    raise PublicationGatewayError(
                        "upload attempt outcome is ambiguous and has no remote ID; reconcile before retrying"
                    )
                attempt.update(state="uploaded", remote_video_id=recovered)
                self._persist_attempt(key, attempt)
            if attempt.get("remote_video_id"):
                video_id = str(attempt["remote_video_id"])
                self._video_id_by_candidate[self._candidate_key(intent)] = video_id
            else:
                video_id = ""
        else:
            video_id = ""
        if not video_id:
            upload_metadata = dict(intent.metadata_payload)
            if self.order_ledger is not None:
                from uuid import uuid4

                marker = "stage-" + uuid4().hex
                if hasattr(self.api, "find_private_upload"):
                    upload_metadata["staging_tag"] = marker
                self._persist_attempt(
                    key,
                    {
                        "staging_tag": marker,
                        "idempotency_key": key,
                        "order_id": intent.order_id,
                        "channel_id": intent.channel_id,
                        "source_hashes": list(intent.source_hashes),
                        "state": "started",
                        "started_at_utc": datetime.now(UTC).isoformat(),
                    },
                )
            video_id = self.api.insert_private_video(
                metadata=upload_metadata, source_sha256=intent.source_hashes[0]
            )
            self._video_id_by_candidate[self._candidate_key(intent)] = video_id
            if self.order_ledger is not None:
                self._persist_attempt(
                    key,
                    {
                        "idempotency_key": key,
                        "order_id": intent.order_id,
                        "channel_id": intent.channel_id,
                        "source_hashes": list(intent.source_hashes),
                        "state": "uploaded",
                        "remote_video_id": video_id,
                        "started_at_utc": (attempt or {}).get("started_at_utc"),
                        "uploaded_at_utc": datetime.now(UTC).isoformat(),
                    },
                )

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

        readback_matches = _metadata_readback_matches(
            self.api,
            video_id,
            dict(intent.metadata_payload),
            attempts=self.metadata_verify_attempts,
        )
        if not readback_matches:
            # Restore the complete pre-write metadata snapshot, including
            # fields outside the requested patch (language fields included).
            self.api.update_metadata(video_id, metadata=dict(before.get("metadata", {})))
            rollback_matches = _metadata_readback_matches(
                self.api,
                video_id,
                dict(before.get("metadata", {})),
                attempts=self.metadata_verify_attempts,
            )
            if not rollback_matches:
                raise PublicationGatewayError(
                    f"metadata readback failed and snapshot rollback could not be verified for {video_id}"
                )
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )

    def _channel_readback_matches(self, expected: dict) -> bool:
        """Poll the channel readback until all three fields match."""
        return self._channel_verdict(expected, None) == "match"

    def _channel_verdict(self, expected: dict, snapshot: dict | None) -> str:
        """Poll until the channel shows ``expected`` and classify the last read.

        ``match``: the three fields equal ``expected``. ``unchanged``: the last read
        still shows the pre-write ``snapshot``. Channel reads lag after a write (seen
        in the first real run), so that means "not visible yet", never a failure.
        ``diverged``: anything else, including a state that is neither.
        """
        total = max(1, self.channel_verify_attempts)
        verdict = "diverged"
        for attempt in range(total):
            remote = self.api.get_channel_branding()
            if all(_readback_field_matches(remote.get(k), v) for k, v in expected.items()):
                return "match"
            if snapshot is not None and all(
                _readback_field_matches(remote.get(k), v) for k, v in snapshot.items()
            ):
                verdict = "unchanged"
            else:
                verdict = "diverged"
            if attempt + 1 < total:
                time.sleep(min(2.0 * (attempt + 1), 10.0))
        return verdict

    def _rollback_channel_branding(
        self, channel_id: str, snapshot: dict, raw_keywords: str, cause: BaseException | None = None
    ) -> None:
        """Restore the raw pre-write values (no keyword formatting, no limit checks)."""
        message = f"channel rollback could not be verified for {channel_id}"
        try:
            self.api.restore_channel_branding(
                channel_id,
                keywords_raw=raw_keywords,
                description=snapshot["description"] or "",
                default_language=snapshot["default_language"] or "",
            )
            verified = self._channel_readback_matches(snapshot)
        except Exception as rollback_exc:
            raise PublicationGatewayError(f"{message}: {rollback_exc}") from (cause or rollback_exc)
        if not verified:
            raise PublicationGatewayError(
                f"channel readback failed and snapshot rollback could not be verified for {channel_id}"
                if cause is None
                else f"{message}: {cause}"
            ) from cause

    def _apply_update_channel_branding(
        self, intent: PublicationIntent, key: str
    ) -> PublicationReceipt:
        """Write keywords, description and default language of the channel.

        The adapter reads the whole brandingSettings and swaps only these three
        sub-fields (channels.update replaces the part). Rollback restores exactly
        these three from the pre-write snapshot; the remaining sub-fields are sent
        back as read at that moment. An unconfirmed rollback raises.
        """
        channel_id = intent.channel_id
        expected = {
            "keywords": list(intent.metadata_payload["keywords"]),
            "description": intent.metadata_payload["description"],
            "default_language": intent.metadata_payload["default_language"],
        }
        # Refused before anything is sent: a rollback is a write too, and must not
        # run on a channel that was never touched.
        try:
            format_keywords(expected["keywords"])
        except ValueError as exc:
            raise PublicationGatewayError(f"palavras-chave do canal inválidas: {exc}") from exc
        if len(expected["description"]) > DESCRIPTION_LIMIT:
            raise PublicationGatewayError(
                f"a descrição do canal passa de {DESCRIPTION_LIMIT} caracteres"
            )
        before = self.api.get_channel_branding()
        if before.get("channel_id") != channel_id:
            raise PublicationGatewayError("o canal lido não é o canal autorizado")
        snapshot = {name: before.get(name) for name in expected}
        raw_keywords = _raw_channel_keywords(before)
        if all(_readback_field_matches(before.get(k), v) for k, v in expected.items()):
            matches = True
        else:
            try:
                self.api.update_channel_branding(channel_id, **expected)
                verdict = self._channel_verdict(expected, snapshot)
            except BaseException as exc:
                # The server may already have applied the change (a timeout, or an
                # interrupt while the readback waits): restore and verify before
                # surfacing the original failure.
                self._rollback_channel_branding(channel_id, snapshot, raw_keywords, cause=exc)
                raise
            matches = verdict == "match"
            if verdict == "diverged":
                self._rollback_channel_branding(channel_id, snapshot, raw_keywords)
            # "unchanged" is not rolled back: nothing visible differs from the
            # snapshot, and undoing a write that may have landed would revert it.
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=channel_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded"
            if matches
            else ("pending" if verdict == "unchanged" else "failed"),
            readback_matches=matches,
            target_kind="channel",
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
            and _thumbnail_urls_match(prior_set_urls, current_urls)
            and (
                not self.require_thumbnail_content
                or _verify_thumbnail_content(
                    self.api, video_id, intent.thumbnail_path or "", attempts=1
                )
            )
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

        readback_matches = False
        verify_attempts = max(1, self.thumbnail_verify_attempts)
        for attempt in range(verify_attempts):
            after = self.api.get_video(video_id)
            set_urls = set(after.get("thumbnail_set_remote_urls", []))
            current_urls = set(after.get("thumbnail_remote_urls", []))
            urls_match = _thumbnail_urls_match(set_urls, current_urls)
            content_matches = not self.require_thumbnail_content or _verify_thumbnail_content(
                self.api, video_id, intent.thumbnail_path or "", attempts=1
            )
            if urls_match and content_matches:
                readback_matches = True
                break
            if attempt + 1 < verify_attempts:
                time.sleep(0.25 * (attempt + 1))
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
            after = self.api.get_video(video_id)
            matches = after.get("privacy_status") == intent.privacy_status
            if not matches:
                prior_privacy = before.get("privacy_status")
                if prior_privacy in {"private", "unlisted", "public"}:
                    self.api.set_privacy(video_id, privacy_status=prior_privacy)
                    rollback = self.api.get_video(video_id)
                    if rollback.get("privacy_status") != prior_privacy:
                        raise PublicationGatewayError(
                            f"privacy readback failed and snapshot rollback could not be verified for {video_id}"
                        )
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
            raise PublicationGatewayError(
                "schedule_publish intent requires scheduled_publish_at_utc"
            )
        video_id = self._resolve_video_id(intent)

        before = self.api.get_video(video_id)
        if before.get("privacy_status") == "public":
            raise PublicationGatewayError(
                f"cannot schedule publishAt for an already-public video: {video_id}"
            )
        prior_schedule = before.get("scheduled_publish_at_utc")
        if prior_schedule:
            try:
                already_matches = datetime.fromisoformat(
                    prior_schedule.replace("Z", "+00:00")
                ) == datetime.fromisoformat(intent.scheduled_publish_at_utc.replace("Z", "+00:00"))
            except (AttributeError, TypeError, ValueError):
                already_matches = False
            if already_matches:
                return PublicationReceipt(
                    idempotency_key=key,
                    remote_video_id=video_id,
                    applied_at_utc=datetime.now(UTC),
                    sent_hashes=intent.source_hashes,
                    processing_status="succeeded",
                    readback_matches=True,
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
        actual = after.get("scheduled_publish_at_utc")
        try:
            readback_matches = isinstance(actual, str) and (
                datetime.fromisoformat(actual.replace("Z", "+00:00"))
                == datetime.fromisoformat(intent.scheduled_publish_at_utc.replace("Z", "+00:00"))
            )
        except (AttributeError, TypeError, ValueError):
            readback_matches = False
        return PublicationReceipt(
            idempotency_key=key,
            remote_video_id=video_id,
            applied_at_utc=datetime.now(UTC),
            sent_hashes=intent.source_hashes,
            processing_status="succeeded" if readback_matches else "failed",
            readback_matches=readback_matches,
        )
