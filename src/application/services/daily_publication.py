"""Remote adapter for the reviewed daily live and candidate packages.

API mutations go through ``PublicationGateway``. Studio mutations use the
same OrderLedger and a separately verified browser adapter.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_media_limits import (
    CUT_MAX,
    CUT_MIN,
    GAMEPLAY_MAX,
    GIGANTE_MAX,
    SHORT_MAX,
    SHORT_MIN,
    is_provisional_title,
)
from src.application.services.daily_session_store import (
    SAO_PAULO,
    VIDEO_ID,
    DailySessionStore,
    read_json,
    write_json,
)
from src.application.services.publication.publication_gateway import (
    PublicationGateway,
    _readback_field_matches,
)
from src.domain.value_objects.owner_order import OwnerOrder
from src.domain.value_objects.publication_intent import PublicationIntent
from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi

SHORT_COVER_NOT_APPLIED = (
    "o YouTube aceitou o envio, mas o Short segue com outra imagem (a API não aplica "
    "capa personalizada a Shorts); defina a capa no Studio"
)


def _sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


PREPARATION_LEAD = timedelta(hours=6)


def _started_after_preparation(started: datetime, state: dict) -> bool:
    """A live belongs to the session if it started after preparation (6h slack).

    Replaces the local-date filter, which missed lives starting after midnight.
    """
    created = state.get("created_at")
    try:
        created_at = datetime.fromisoformat(str(created).replace("Z", "+00:00"))
    except ValueError:
        created_at = None
    if created_at is None or created_at.tzinfo is None:
        date = state["date"]
        return isinstance(date, str) and started.astimezone(SAO_PAULO).date().isoformat() == date
    return started >= created_at - PREPARATION_LEAD


def _gameplay_limit(package: dict) -> float:
    """Longest accepted gameplay: a gigante compilation may run to its 75 min ceiling.

    The signal is the pair a compilation always carries: the ``compilacao-`` session and
    the ``gigante`` moment source; either one alone keeps the ordinary maximum.
    """
    if package.get("moment_source") == "gigante" and str(package.get("session_id", "")).startswith(
        "compilacao-"
    ):
        return GIGANTE_MAX
    return GAMEPLAY_MAX


@dataclass
class DailyPublication:
    """Default web composition.

    Construct with the same session store as ``DailyWorkflow``; optionally
    inject a client factory and ledger for controlled/local composition.
    """

    store: DailySessionStore
    ledger: OrderLedger = field(default_factory=OrderLedger)
    client_factory: Any = None
    studio_surface: Any = None

    @cached_property
    def _client(self):
        if self.client_factory is not None:
            return self.client_factory()
        from src.interfaces.cli.live_session_commands import _build_youtube_client

        return _build_youtube_client()

    @cached_property
    def _studio_adapter(self):
        if self.studio_surface is not None:
            return self.studio_surface
        from src.application.services.daily_studio import load_studio_adapter

        return load_studio_adapter()

    def _run_studio(
        self,
        operations: list[dict],
        *,
        auth,
        channel_id: str,
        video_id: str,
        ledger_operation: str,
        target: str,
    ) -> list[dict]:
        from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID
        from src.application.services.daily_studio import run_daily_studio

        if not operations:
            return []
        if channel_id == BERTO_EDITORIAL_CHANNEL_ID:
            # Do not resolve the configured adapter: even importing its factory
            # may start an unauthorized browser operation. Keep assisted tasks
            # subject to the same ledger checks and local target validation.
            for _operation in operations:
                self.ledger.check(
                    auth, channel_id=channel_id, operation=ledger_operation, target=target
                )
            return run_daily_studio(operations, channel_id=channel_id, video_id=video_id)
        try:
            adapter = self._studio_adapter
        except Exception as exc:
            pending = run_daily_studio(operations, channel_id=channel_id, video_id=video_id)
            for item in pending:
                item["reason"] = (
                    f"Configuração do adaptador do Studio indisponível ({type(exc).__name__})."
                )
            return pending
        results = []
        for operation in operations:
            self.ledger.check(
                auth, channel_id=channel_id, operation=ledger_operation, target=target
            )
            results.extend(
                run_daily_studio(
                    [operation], channel_id=channel_id, video_id=video_id, surface=adapter
                )
            )
        return results

    def _package(self, package_path: str | Path) -> tuple[Path, dict[str, Any], str]:
        path = Path(package_path).resolve(strict=True)
        raw = path.read_bytes()
        try:
            package = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("package must be valid UTF-8 JSON") from exc
        if (
            not isinstance(package, dict)
            or package.get("report", {}).get("status") != "READY_FOR_REVIEW"
        ):
            raise ValueError("package report.status must be READY_FOR_REVIEW")
        return path, package, hashlib.sha256(raw).hexdigest()

    def _session(self, session_id: str) -> dict[str, Any]:
        state = self.store.load(session_id)
        if state["channel_id"] != self.store.channel_id:
            raise ValueError("session channel does not match the configured channel")
        return state

    def _register(
        self, *, state: dict[str, Any], target: str, operations: set[str], path: Path, digest: str
    ) -> str:
        # Reuse an equivalent unexpired order after a process restart instead
        # of minting parallel authorizations for the same reviewed package.
        for order_path in sorted(self.ledger.root.glob("*.json")):
            try:
                existing = json.loads(order_path.read_text(encoding="utf-8"))
                expires = datetime.fromisoformat(existing["expires_at"])
            except (OSError, KeyError, ValueError, json.JSONDecodeError):
                continue
            if (
                existing.get("channel_id") == state["channel_id"]
                and existing.get("target") == target
                and existing.get("operations") == sorted(operations)
                and existing.get("payload_sha256") == digest
                and existing.get("finalized_at") is None
                and expires > datetime.now(UTC)
            ):
                return str(existing["order_id"])
        order = OwnerOrder(
            channel_id=state["channel_id"],
            target=target,
            operations=frozenset(operations),
            selection_policy="all_strong",
            schedule_slots=(),
            cost_policy="standard",
            algorithm_versions={"daily_publication": "1"},
            issued_at=datetime.now(UTC),
        )
        order_id = f"{state['session_id'][:100]}-daily-{secrets.token_hex(6)}"
        self.ledger.register(order_id, order, package_path=str(path), payload_sha256=digest)
        return order_id

    @staticmethod
    def _verify_package_session(package: dict[str, Any], state: dict[str, Any]) -> None:
        if package.get("channel_id") != state["channel_id"]:
            raise ValueError("package channel_id does not match the session")
        if package.get("session_id") != state["session_id"]:
            raise ValueError("package session_id does not match the session")
        if package.get("run_id", package["session_id"]) != state["run_id"]:
            raise ValueError("package run_id does not match the session")
        if package.get("local_date") != state["date"]:
            raise ValueError("package local_date does not match the session date")
        if package.get("kind") == "live" and package.get("created_at") != state["created_at"]:
            raise ValueError("live package created_at does not match the session")

    def register_live(
        self,
        *,
        channel_id: str,
        session_id: str,
        package_path: str,
        recovery_approval_sha256: str | None = None,
    ) -> str:
        state = self._session(session_id)
        if channel_id != state["channel_id"] or state.get("ended_at"):
            raise ValueError("live order channel/session is invalid or the session has ended")
        path, package, digest = self._package(package_path)
        self._verify_package_session(package, state)
        if not isinstance(package.get("metadata"), dict):
            raise ValueError("live package metadata must be an object")
        required = {
            "title",
            "description",
            "tags",
            "category_id",
            "default_language",
            "default_audio_language",
        }
        if required - package["metadata"].keys():
            raise ValueError("live metadata is missing one or more research fields")
        ops = {"metadata"}
        thumb_path = package.get("thumbnail_path")
        if package.get("thumbnail_policy") == "custom":
            if not thumb_path or _sha256(thumb_path) != package.get("thumbnail_sha256"):
                raise ValueError("custom live thumbnail is missing or its hash does not match")
            ops.add("thumbnail")
        elif package.get("thumbnail_policy") not in {"keep_current", "platform_default"}:
            raise ValueError("unsupported live thumbnail policy")
        target = "next_live_once"
        recovery = package.get("recovery")
        if recovery is not None or state.get("recovery") is not None:
            from src.application.services.live_recovery import load_recovery_child

            if not isinstance(recovery, dict) or recovery_approval_sha256 != digest:
                raise ValueError("Recovery requires explicit approval of the exact package hash")
            target = str(recovery.get("target_video_id") or "")
            load_recovery_child(
                self.store, self.ledger, recovery["source_session_id"], target, expected_sha=digest
            )
            prior_order = state.get("live_order")
            if prior_order:
                record, _ = self.ledger.load_package(prior_order)
                if (
                    record.get("target") != target
                    or record.get("channel_id") != channel_id
                    or record.get("payload_sha256") != digest
                    or record.get("operations") != sorted(ops)
                ):
                    raise ValueError(
                        "Existing recovery order differs from the approved target or hash"
                    )
                if not record.get("finalized_at") and datetime.fromisoformat(
                    record["expires_at"]
                ) <= datetime.now(UTC):
                    raise ValueError(
                        "Existing recovery order expired; reconcile before a new explicit order"
                    )
                return str(prior_order)
        elif recovery_approval_sha256 is not None:
            raise ValueError("Recovery approval cannot activate a normal live package")
        return self._register(state=state, target=target, operations=ops, path=path, digest=digest)

    def _remote(self, session_id: str, state: dict[str, Any]):
        client = self._client
        channel = asyncio.run(client.get_authenticated_channel())
        if channel.youtube_channel_id != state["channel_id"]:
            raise ValueError("authenticated channel does not match the session")
        api = YouTubeRemoteWriteApi(
            client,
            state["channel_id"],
            self.store.directory(session_id) / "remote_attestations.json",
        )
        gateway = PublicationGateway(
            api, state["channel_id"], order_ledger=self.ledger, processing_poll_limit=1
        )
        gateway.metadata_verify_attempts = 10
        gateway.require_thumbnail_content = True
        gateway.thumbnail_verify_attempts = 1
        return client, api, gateway

    def apply_live(self, *, order_id: str, session_id: str, wait_seconds: int) -> dict[str, Any]:
        if wait_seconds < 0:
            raise ValueError("wait_seconds must be non-negative")
        state = self._session(session_id)
        if state.get("ended_at"):
            raise ValueError("cannot activate a live after its session ended")
        record, raw = self.ledger.load_package(order_id)
        if record.get("finalized_at") and state.get("live_order") == order_id:
            prior = state.get("live_result", {})
            if not isinstance(prior, dict):
                raise ValueError("stored live result must be an object")
            if prior.get("status") == "VERIFIED":
                if state.get("recovery") is not None and not (
                    state.get("live_api_package_sha256") == record.get("payload_sha256")
                    and record.get("target")
                    == state["recovery"].get("target_video_id")
                    == prior.get("video_id")
                    == state.get("live_id")
                    and prior.get("metadata_readback_matches") is True
                    and prior.get("thumbnail_readback_matches") is True
                ):
                    return {
                        "status": "PENDING",
                        "reason": "Finalized recovery order/readback digest needs reconciliation.",
                    }
                return prior
        package = json.loads(raw)
        self._verify_package_session(package, state)
        recovery = package.get("recovery")
        recovery_target = None
        if recovery is not None or state.get("recovery") is not None:
            from src.application.services.live_recovery import load_recovery_child

            if not isinstance(recovery, dict):
                raise ValueError("Recovery provenance is missing")
            recovery_target = recovery.get("target_video_id")
            if not isinstance(recovery_target, str) or not VIDEO_ID.fullmatch(recovery_target):
                raise ValueError("Recovery target is invalid")
            _, source_package = load_recovery_child(
                self.store,
                self.ledger,
                recovery["source_session_id"],
                recovery_target,
                expected_sha=record["payload_sha256"],
            )
        expected_target = recovery_target if recovery_target else "next_live_once"
        if record["channel_id"] != state["channel_id"] or record["target"] != expected_target:
            raise ValueError("live order does not match this session/channel")
        auth = self.ledger.authorization_for(order_id)
        self.ledger.check(
            auth,
            channel_id=state["channel_id"],
            operation="update_metadata",
            target=expected_target,
        )
        custom = package.get("thumbnail_policy") == "custom"
        thumb_hash = package.get("thumbnail_sha256")
        if custom and (not thumb_hash or _sha256(package["thumbnail_path"]) != thumb_hash):
            raise ValueError("A thumbnail da live foi alterada após a autorização.")
        client, api, gateway = self._remote(session_id, state)
        if recovery_target is not None:
            from src.application.services.live_recovery import verify_remote_recovery

            # Revalidate fresh source and complete active inventory immediately
            # before any mutation. Recovery never uses the ordinary next-live selector.
            observation = verify_remote_recovery(
                client, api, state["channel_id"], source_package, recovery
            )
            state["recovery_preflight"] = observation
            live_id = recovery_target
        else:
            deadline = time.monotonic() + wait_seconds
            ambiguous_live_ids = None
            while True:
                active = asyncio.run(client.list_live_broadcasts(broadcast_status="active"))
                eligible = []
                for row in active:
                    started = row.get("actual_start")
                    if not started:
                        continue
                    try:
                        when = datetime.fromisoformat(started.replace("Z", "+00:00"))
                    except (TypeError, ValueError):
                        continue
                    if when.tzinfo and _started_after_preparation(when, state):
                        eligible.append(row)
                if len(eligible) > 1:
                    # Multiple active broadcasts on this session date - ambiguous, don't guess
                    ambiguous_live_ids = [
                        str(row.get("broadcast_id")) for row in eligible if row.get("broadcast_id")
                    ]
                    break
                if eligible:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # No active broadcast found before deadline
                    return {
                        "status": "FAILED_BLOCKING",
                        "reason": "no active broadcast has started since this session was prepared",
                        "video_id": None,
                        "live_id": None,
                    }
                time.sleep(min(5.0, remaining))

            # If multiple eligible broadcasts found, return failure without guessing
            if ambiguous_live_ids:
                return {
                    "status": "FAILED_BLOCKING",
                    "reason": "multiple active broadcasts started since this session was prepared",
                    "candidates": ambiguous_live_ids,
                    "video_id": None,
                    "live_id": None,
                }
            live_id = str(eligible[0]["broadcast_id"])
        if not VIDEO_ID.fullmatch(live_id):
            raise ValueError("Identificador remoto inválido para a transmissão ativa.")
        bound_id = state.get("live_id")
        if bound_id and bound_id != live_id:
            raise ValueError("the eligible active live differs from the session's existing binding")
        before = api.get_video(live_id)
        if before.get("channel_id") != state["channel_id"]:
            raise ValueError("A transmissão consultada pertence a outro canal.")
        # Persist binding before the first remote mutation so a restart cannot
        # silently attach this order to a different broadcast.
        binding_warning = (
            "Live binding is committed. If interrupted, resume this same session/order; "
            "do not register a second live order."
        )
        state.update(live_id=live_id, live_order=order_id, live_binding_warning=binding_warning)
        self.store.save(state)
        source_hash = hashlib.sha256(f"{live_id}:{record['payload_sha256']}".encode()).hexdigest()
        api.attest_existing_video(live_id, source_sha256=source_hash)
        if recovery_target is not None:
            snapshot = self.store.directory(session_id) / "snapshots" / f"{order_id}-{live_id}.json"
            prior_snapshot_hash = state.get("recovery_snapshot_sha256")
            if snapshot.is_symlink() or (
                prior_snapshot_hash
                and (not snapshot.is_file() or _sha256(snapshot) != prior_snapshot_hash)
            ):
                raise ValueError("Recovery snapshot changed or is absent; reconcile before writing")
            self._snapshot(session_id, order_id, live_id, before)
            if (
                snapshot.is_symlink()
                or read_json(snapshot).get("channel_id") != state["channel_id"]
            ):
                raise ValueError("Recovery snapshot target is not verified")
            state["recovery_snapshot_sha256"] = _sha256(snapshot)
            self.store.save(state)
        else:
            self._snapshot(session_id, order_id, live_id, before)
        prepared = package["metadata"]
        metadata = {
            key: prepared[key]
            for key in (
                "title",
                "description",
                "tags",
                "category_id",
                "default_language",
                "default_audio_language",
            )
            if prepared.get(key) is not None
        }
        metadata_intent = PublicationIntent(
            record["owner_order_hash"],
            state["channel_id"],
            session_id,
            live_id,
            "update_metadata",
            (source_hash,),
            metadata_payload=metadata,
            order_id=order_id,
        )
        gateway.seed_existing_video(metadata_intent, video_id=live_id)
        metadata_result = gateway.apply(metadata_intent, authorization=auth)
        if not metadata_result.readback_matches:
            return {
                "status": "PENDING",
                "video_id": live_id,
                "live_id": live_id,
                "binding_persisted_before_write": True,
                "warning": binding_warning,
            }
        thumbnail_result = None
        if custom:
            if recovery_target is not None:
                from src.application.services.live_recovery import verify_remote_recovery

                state["recovery_preflight"] = verify_remote_recovery(
                    client, api, state["channel_id"], source_package, recovery
                )
                self.store.save(state)
            thumb = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                session_id,
                live_id,
                "set_thumbnail",
                (source_hash,),
                thumbnail_sha256=thumb_hash,
                thumbnail_path=package["thumbnail_path"],
                order_id=order_id,
            )
            gateway.seed_existing_video(thumb, video_id=live_id)
            thumbnail_result = gateway.apply(thumb, authorization=auth)
            if not thumbnail_result.readback_matches:
                return {
                    "status": "PENDING",
                    "video_id": live_id,
                    "live_id": live_id,
                    "binding_persisted_before_write": True,
                    "warning": binding_warning,
                }
        result = {
            "status": "VERIFIED",
            "video_id": live_id,
            "live_id": live_id,
            "thumbnail_policy": package["thumbnail_policy"],
            "metadata_readback_matches": True,
            "thumbnail_readback_matches": None if thumbnail_result is None else True,
            "binding_persisted_before_write": True,
            "warning": binding_warning,
        }
        state.update(live_id=live_id, live_order=order_id, live_result=result)
        if recovery_target is not None:
            # The exact readback digest and result must become durable together
            # before the ledger is finalized; resume can detect either crash window.
            state["live_api_package_sha256"] = record["payload_sha256"]
        self.store.save(state)
        self.ledger.finalize(order_id)
        return result

    def register_candidate(
        self,
        *,
        channel_id: str,
        session_id: str,
        live_id: str,
        package_path: str,
        review_order_id: str | None = None,
    ) -> str:
        state = self._session(session_id)
        if (
            channel_id != state["channel_id"]
            or state.get("live_id") != live_id
            or not state.get("ended_at")
        ):
            raise ValueError("candidate live_id must match the ended session's source live")
        path, package, digest = self._package(package_path)
        self._verify_package_session(package, state)
        if package.get("live_id") != live_id:
            raise ValueError("candidate package source does not match the session")
        if package.get("kind") not in {"shorts", "cuts", "gameplay"}:
            raise ValueError("candidate kind must be shorts, cuts, or gameplay")
        if not package.get("candidate_id"):
            raise ValueError("candidate_id is required")
        if not all(
            package.get(key)
            for key in ("video_path", "video_sha256", "title", "description", "category_id")
        ):
            raise ValueError("candidate package is missing rendered media or metadata")
        if is_provisional_title(package["title"]):
            raise ValueError("O título provisório exige revisão individual do conteúdo.")
        if _sha256(package["video_path"]) != package["video_sha256"]:
            raise ValueError("video_sha256 does not match rendered video bytes")
        if package.get("source_sha256") and not re.fullmatch(
            r"[0-9a-f]{64}", package["source_sha256"]
        ):
            raise ValueError("source_sha256 must be a SHA-256 digest")
        if package.get("final_privacy") not in {"private", "unlisted", "public"}:
            raise ValueError("invalid final_privacy")
        if review_order_id is None:
            self._validate_media(package)
        else:
            from src.application.services.daily_shorts_review import verified_review

            verified_review(self.store, session_id, review_order_id, package)
        policy = package.get("thumbnail_policy", "platform_default")
        if policy not in {"platform_default", "custom"}:
            raise ValueError("thumbnail_policy must be platform_default or custom")
        existing_video_id = package.get("existing_video_id")
        if existing_video_id is not None:
            if not VIDEO_ID.fullmatch(str(existing_video_id)):
                raise ValueError("existing_video_id is invalid")
            ops = {"metadata"}
            if policy == "custom":
                ops.add("thumbnail")
        else:
            ops = {"publish", "metadata"}
        if policy == "custom":
            if not package.get("thumbnail_path") or _sha256(
                package["thumbnail_path"]
            ) != package.get("thumbnail_sha256"):
                raise ValueError("custom thumbnail is missing or its hash does not match")
            ops.add("thumbnail")
        if package.get("publish_at"):
            ops.add("schedule")
        elif package.get("final_privacy") != "private":
            ops.add("set_privacy")
        if review_order_id is not None:
            from src.application.services.daily_shorts_review import PRIVATE_OPS

            if ops != PRIVATE_OPS:
                raise ValueError("reviewed Short requires exact private upload operations")
            claims = package["review_proof"]["claims"]
            issued = datetime.fromisoformat(claims["issued_at"]).astimezone(UTC)
            expires = datetime.fromisoformat(claims["expires_at"]).astimezone(UTC)
            if datetime.now(UTC) >= expires:
                raise ValueError("review expired")
            if (self.ledger.root / f"{review_order_id}.json").exists():
                record, raw = self.ledger.load_package(review_order_id)
                if (
                    record["channel_id"] != state["channel_id"]
                    or record["target"] != package["candidate_id"]
                    or record["operations"] != sorted(ops)
                    or record["payload_sha256"] != digest
                ):
                    raise ValueError("review order already exists for another package")
                return review_order_id
            order = OwnerOrder(
                channel_id=state["channel_id"],
                target=package["candidate_id"],
                operations=frozenset(ops),
                selection_policy="all_strong",
                schedule_slots=(),
                cost_policy="standard",
                algorithm_versions={"daily_shorts_review": "1"},
                issued_at=issued,
            )
            self.ledger.register(
                review_order_id,
                order,
                package_path=str(path),
                payload_sha256=digest,
                ttl=expires - issued,
            )
            return review_order_id
        return self._register(
            state=state,
            target=str(package["candidate_id"]),
            operations=ops,
            path=path,
            digest=digest,
        )

    def publish_existing_candidate(
        self, *, order_id: str, session_id: str, video_id: str
    ) -> dict[str, Any]:
        """Apply a reviewed package to a video uploaded by an earlier run."""
        if order_id.startswith("short-review-"):
            raise ValueError("private reviewed Short cannot authorize existing video mutations")
        if not VIDEO_ID.fullmatch(video_id):
            raise ValueError("existing video ID is invalid")
        state = self._session(session_id)
        record, raw = self.ledger.load_package(order_id)
        package = json.loads(raw)
        self._verify_package_session(package, state)
        if package.get("existing_video_id") != video_id:
            raise ValueError("existing video does not match the reviewed package")
        if record["channel_id"] != state["channel_id"]:
            raise ValueError("existing video order does not match the session channel")
        if package.get("report", {}).get("status") != "READY_FOR_REVIEW":
            raise ValueError("existing video package report is not READY_FOR_REVIEW")
        auth = self.ledger.authorization_for(order_id)
        client, api, gateway = self._remote(session_id, state)
        remote = api.get_video(video_id)
        if remote.get("channel_id") != state["channel_id"]:
            raise ValueError("existing video belongs to another channel")
        expected_hash = package.get("video_sha256")
        if expected_hash and remote.get("source_sha256") != expected_hash:
            raise ValueError("existing video does not match the reviewed media hash")
        self._snapshot(session_id, order_id, video_id, remote)
        metadata = {
            key: package.get(key)
            for key in (
                "title",
                "description",
                "tags",
                "category_id",
                "default_language",
                "default_audio_language",
            )
            if package.get(key) is not None
        }
        metadata_intent = PublicationIntent(
            record["owner_order_hash"],
            state["channel_id"],
            state["live_id"],
            str(package["candidate_id"]),
            "update_metadata",
            (expected_hash or video_id,),
            metadata_payload=metadata,
            order_id=order_id,
        )
        gateway.seed_existing_video(metadata_intent, video_id=video_id)
        metadata_result = gateway.apply(metadata_intent, authorization=auth)
        if not metadata_result.readback_matches:
            return {"status": "PENDING", "video_id": video_id, "reason": "REMOTE_METADATA_MISMATCH"}

        if package.get("thumbnail_only"):
            thumb = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                state["live_id"],
                str(package["candidate_id"]),
                "set_thumbnail",
                (expected_hash or video_id,),
                thumbnail_sha256=package.get("thumbnail_sha256"),
                thumbnail_path=package.get("thumbnail_path"),
                order_id=order_id,
            )
            gateway.seed_existing_video(thumb, video_id=video_id)
            receipt = gateway.apply(thumb, authorization=auth)
            return {
                "status": "VERIFIED" if receipt.readback_matches else "PENDING",
                "video_id": video_id,
                "thumbnail_policy": "custom",
                "thumbnail_readback_matches": receipt.readback_matches,
            }

        publish_at = package.get("publish_at")
        api.get_video(video_id)
        if publish_at:
            visibility_intent = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                state["live_id"],
                str(package["candidate_id"]),
                "schedule_publish",
                (expected_hash or video_id,),
                scheduled_publish_at_utc=publish_at,
                order_id=order_id,
            )
            expected_status = "SCHEDULED"
        elif package.get("final_privacy") == "public":
            visibility_intent = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                state["live_id"],
                str(package["candidate_id"]),
                "set_privacy",
                (expected_hash or video_id,),
                privacy_status="public",
                order_id=order_id,
            )
            expected_status = "PUBLISHED"
        else:
            visibility_intent = None
            expected_status = "VERIFIED"
        if visibility_intent is not None:
            gateway.seed_existing_video(visibility_intent, video_id=video_id)
            if not gateway.apply(visibility_intent, authorization=auth).readback_matches:
                return {
                    "status": "PENDING",
                    "video_id": video_id,
                    "reason": "REMOTE_VISIBILITY_MISMATCH",
                }
        if package.get("thumbnail_policy") == "custom":
            thumb = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                state["live_id"],
                str(package["candidate_id"]),
                "set_thumbnail",
                (expected_hash or video_id,),
                thumbnail_sha256=package.get("thumbnail_sha256"),
                thumbnail_path=package.get("thumbnail_path"),
                order_id=order_id,
            )
            gateway.seed_existing_video(thumb, video_id=video_id)
            if not gateway.apply(thumb, authorization=auth).readback_matches:
                return {
                    "status": "PENDING",
                    "video_id": video_id,
                    "reason": "REMOTE_THUMBNAIL_MISMATCH",
                }
        after = api.get_video(video_id)
        if publish_at:
            visible = self._visibility_matches(after, package)
        else:
            visible = after.get("privacy_status") == package.get("final_privacy", "private")
        if not visible:
            return {
                "status": "PENDING",
                "video_id": video_id,
                "reason": "REMOTE_VISIBILITY_MISMATCH",
            }
        result = {
            "status": expected_status,
            "video_id": video_id,
            "thumbnail_policy": package.get("thumbnail_policy", "platform_default"),
            "metadata_readback_matches": True,
            "remote_duration_seconds": after.get("duration_seconds"),
        }
        row = state.get("candidates", {}).get(str(package["candidate_id"]))
        if row is not None:
            row["result"] = result
            row["existing_video_id"] = video_id
            self.store.save(state)
        self.ledger.finalize(order_id)
        return result

    def apply_optimization(
        self, *, order_id: str, state: dict[str, Any], video_id: str
    ) -> dict[str, Any]:
        """Apply a reviewed metadata package to one existing owned video (any privacy).

        Visibility is never touched. Snapshot, ledger authorization, readback and
        rollback come from the gateway; a finalized order is idempotent.
        """
        if not VIDEO_ID.fullmatch(video_id):
            raise ValueError("video ID is invalid")
        record, raw = self.ledger.load_package(order_id)
        package = json.loads(raw)
        self._verify_package_session(package, state)
        if package.get("existing_video_id") != video_id or record["target"] != video_id:
            raise ValueError("optimization order does not match the target video")
        if record["channel_id"] != state["channel_id"]:
            raise ValueError("optimization order does not match the channel")
        if record.get("finalized_at"):
            return {"status": "VERIFIED", "video_id": video_id, "idempotent": True}
        auth = self.ledger.authorization_for(order_id)
        self.ledger.check(
            auth, channel_id=state["channel_id"], operation="update_metadata", target=video_id
        )
        session_id = state["session_id"]
        client, api, gateway = self._remote(session_id, state)
        remote = api.get_video(video_id)
        if remote.get("channel_id") != state["channel_id"]:
            raise ValueError("video belongs to another channel")
        self._snapshot(session_id, order_id, video_id, remote)
        metadata = {
            key: package[key]
            for key in ("title", "description", "tags", "category_id")
            if package.get(key) is not None
        }
        intent = PublicationIntent(
            record["owner_order_hash"],
            state["channel_id"],
            video_id,
            video_id,
            "update_metadata",
            (video_id,),
            metadata_payload=metadata,
            order_id=order_id,
        )
        gateway.seed_existing_video(intent, video_id=video_id)
        receipt = gateway.apply(intent, authorization=auth)
        if not receipt.readback_matches:
            return {"status": "PENDING", "video_id": video_id, "reason": "REMOTE_METADATA_MISMATCH"}
        thumbnail = None
        if package.get("thumbnail_path"):
            if _sha256(package["thumbnail_path"]) != package.get("thumbnail_sha256"):
                raise ValueError("thumbnail changed after review")
            thumb = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                video_id,
                video_id,
                "set_thumbnail",
                (video_id,),
                thumbnail_sha256=package["thumbnail_sha256"],
                thumbnail_path=package["thumbnail_path"],
                order_id=order_id,
            )
            gateway.seed_existing_video(thumb, video_id=video_id)
            try:
                applied = gateway.apply(thumb, authorization=auth).readback_matches
                error = None if applied else SHORT_COVER_NOT_APPLIED
            except Exception as exc:  # the verified metadata stays; the cover is reported
                applied, error = False, " ".join(f"{type(exc).__name__}: {exc}".split())[:300]
            thumbnail = {"applied": applied, "sha256": package["thumbnail_sha256"]}
            if error:
                thumbnail["error"] = error
        after = api.get_video(video_id)
        if after.get("privacy_status") != remote.get("privacy_status"):
            raise ValueError("optimization must not change the video visibility")
        self.ledger.finalize(order_id)
        result = {
            "status": "VERIFIED",
            "video_id": video_id,
            "metadata_readback_matches": True,
            "privacy_status": after.get("privacy_status"),
        }
        if thumbnail is not None:
            result["thumbnail"] = thumbnail
        return result

    def register_optimization(self, *, state: dict[str, Any], package_path: str) -> str:
        path, package, digest = self._package(package_path)
        self._verify_package_session(package, state)
        if not VIDEO_ID.fullmatch(str(package.get("existing_video_id", ""))):
            raise ValueError("existing_video_id is invalid")
        for key in ("title", "description"):
            if not str(package.get(key) or "").strip():
                raise ValueError(f"{key} is required")
        operations = {"metadata"}
        if package.get("thumbnail_path"):
            # Spec 002 RF-13 (D-05): `otimização máxima` always replaces the cover
            # when a hash-bound art exists in the reviewed package.
            if _sha256(package["thumbnail_path"]) != package.get("thumbnail_sha256"):
                raise ValueError("thumbnail changed after review")
            operations.add("thumbnail")
        return self._register(
            state=state,
            target=package["existing_video_id"],
            operations=operations,
            path=path,
            digest=digest,
        )

    # Spec 017: seconds to wait before re-checking a cover the CDN may still serve stale.
    cover_retry_seconds: float = 15.0

    def register_cover(self, *, state: dict[str, Any], package_path: str) -> str:
        """Order to replace ONLY the cover of one existing owned video (spec 017).

        The package must be ``kind: "cover"``, READY_FOR_REVIEW and bound to the image by
        SHA-256. The order carries the single operation ``thumbnail``: no metadata and
        no visibility can be written under it.
        """
        path, package, digest = self._package(package_path)
        self._verify_package_session(package, state)
        if package.get("kind") != "cover":
            raise ValueError("cover package kind must be 'cover'")
        if not VIDEO_ID.fullmatch(str(package.get("existing_video_id", ""))):
            raise ValueError("existing_video_id is invalid")
        if not package.get("thumbnail_path") or _sha256(package["thumbnail_path"]) != package.get(
            "thumbnail_sha256"
        ):
            raise ValueError("thumbnail changed after review")
        return self._register(
            state=state,
            target=package["existing_video_id"],
            operations={"thumbnail"},
            path=path,
            digest=digest,
        )

    def apply_cover(self, *, order_id: str, state: dict[str, Any], video_id: str) -> dict[str, Any]:
        """Apply a reviewed cover to one existing owned video; metadata and visibility untouched.

        Snapshot, ledger authorization and readback come from the gateway. A readback
        mismatch is re-checked once after ``cover_retry_seconds`` (CDN lag, see
        docs/AGENTS_NOTES.md); the order is finalized only after a verified readback.
        """
        if not VIDEO_ID.fullmatch(video_id):
            raise ValueError("video ID is invalid")
        record, raw = self.ledger.load_package(order_id)
        package = json.loads(raw)
        self._verify_package_session(package, state)
        if (
            package.get("kind") != "cover"
            or package.get("existing_video_id") != video_id
            or record["target"] != video_id
        ):
            raise ValueError("cover order does not match the target video")
        if record["channel_id"] != state["channel_id"]:
            raise ValueError("cover order does not match the channel")
        if record.get("finalized_at"):
            return {"status": "VERIFIED", "video_id": video_id, "idempotent": True}
        if _sha256(package["thumbnail_path"]) != package.get("thumbnail_sha256"):
            raise ValueError("thumbnail changed after review")
        auth = self.ledger.authorization_for(order_id)
        self.ledger.check(
            auth, channel_id=state["channel_id"], operation="set_thumbnail", target=video_id
        )
        session_id = state["session_id"]
        client, api, gateway = self._remote(session_id, state)
        remote = api.get_video(video_id)
        if remote.get("channel_id") != state["channel_id"]:
            raise ValueError("video belongs to another channel")
        self._snapshot(session_id, order_id, video_id, remote)
        intent = PublicationIntent(
            record["owner_order_hash"],
            state["channel_id"],
            video_id,
            video_id,
            "set_thumbnail",
            (video_id,),
            thumbnail_sha256=package["thumbnail_sha256"],
            thumbnail_path=package["thumbnail_path"],
            order_id=order_id,
        )
        gateway.seed_existing_video(intent, video_id=video_id)
        error: str | None = None
        applied = False
        for attempt in range(2):
            try:
                applied = bool(gateway.apply(intent, authorization=auth).readback_matches)
                error = None if applied else "REMOTE_THUMBNAIL_MISMATCH"
            except Exception as exc:  # the cover is reported; nothing else was written
                applied, error = False, " ".join(f"{type(exc).__name__}: {exc}".split())[:300]
            if applied or attempt == 1:
                break
            time.sleep(self.cover_retry_seconds)
        after = api.get_video(video_id)
        if after.get("privacy_status") != remote.get("privacy_status"):
            raise ValueError("cover change must not change the video visibility")
        if not applied:
            return {"status": "PENDING", "video_id": video_id, "reason": error}
        self.ledger.finalize(order_id)
        return {
            "status": "VERIFIED",
            "video_id": video_id,
            "thumbnail": {"applied": True, "sha256": package["thumbnail_sha256"]},
        }

    def publish_candidate(self, *, order_id: str, session_id: str) -> dict[str, Any]:
        if order_id.startswith("short-review-"):
            from src.application.services.daily_session_store import file_lock

            # Serialize retries of the same signed review order, not just nonce claim.
            # Separate lock avoids re-entering the DailyWorkflow session lock.
            with file_lock(self.store.root / ".short-review-upload.lock"):
                return self._publish_candidate(order_id=order_id, session_id=session_id)
        return self._publish_candidate(order_id=order_id, session_id=session_id)

    def _publish_candidate(self, *, order_id: str, session_id: str) -> dict[str, Any]:
        state = self._session(session_id)
        live_id = state.get("live_id")
        if not state.get("ended_at") or not live_id:
            raise ValueError(
                "candidate publication requires an ended session with its source live_id"
            )
        record, raw = self.ledger.load_package(order_id)
        package = json.loads(raw)
        self._verify_package_session(package, state)
        if record.get("finalized_at"):
            prior = (
                state.get("candidates", {})
                .get(str(package.get("candidate_id")), {})
                .get("result", {})
            )
            if not isinstance(prior, dict):
                raise ValueError("stored candidate result must be an object")
            if prior.get("status") in {"VERIFIED", "PUBLISHED", "SCHEDULED"}:
                return prior
        if record["channel_id"] != state["channel_id"] or record["target"] != str(
            package.get("candidate_id")
        ):
            raise ValueError("candidate order does not match this session/channel/candidate")
        if package.get("report", {}).get("status") != "READY_FOR_REVIEW":
            raise ValueError("candidate package report is not READY_FOR_REVIEW")
        if package.get("live_id") != live_id:
            raise ValueError("candidate package source does not match the session")
        if _sha256(package["video_path"]) != package.get("video_sha256"):
            raise ValueError("rendered video changed after review")
        reviewed = order_id.startswith("short-review-")

        def verify_before_write() -> None:
            if reviewed:
                from src.application.services.daily_shorts_review import (
                    PRIVATE_OPS,
                    verified_review,
                )

                if record["operations"] != sorted(PRIVATE_OPS):
                    raise ValueError("reviewed Short order operation mismatch")
                verified_review(self.store, session_id, order_id, package)

        if reviewed:
            from src.infrastructure.video.ffprobe import FFProbeWrapper

            verify_before_write()
            expected_duration = FFProbeWrapper.probe_video(package["video_path"]).duration_seconds
        else:
            expected_duration = self._validate_media(package)
        auth = self.ledger.authorization_for(order_id)
        self.ledger.check(
            auth,
            channel_id=state["channel_id"],
            operation="upload_private",
            target=record["target"],
        )
        source_hash = package.get("source_sha256")
        if not isinstance(source_hash, str) or len(source_hash) != 64:
            raise ValueError("candidate package requires source_sha256 for the original source")
        if not re.fullmatch(r"[0-9a-f]{64}", source_hash):
            raise ValueError("source_sha256 must be a SHA-256 digest")
        video_hash = package["video_sha256"]
        thumbnail_policy = package.get("thumbnail_policy", "platform_default")
        metadata = {
            "file_path": package["video_path"],
            "title": package["title"],
            "description": package["description"],
            "tags": package.get("tags", []),
            "category_id": str(package["category_id"]),
            "default_language": package.get("default_language"),
            "default_audio_language": package.get("default_audio_language"),
        }
        upload = PublicationIntent(
            record["owner_order_hash"],
            state["channel_id"],
            live_id,
            str(package["candidate_id"]),
            "upload_private",
            (video_hash, source_hash),
            metadata_payload=metadata,
            privacy_status="private",
            order_id=order_id,
        )

        attempt = None
        if reviewed:
            from src.application.services.publication.publication_gateway import (
                reviewed_upload_attempt,
            )

            receipt_root = Path(os.getenv("STORAGE_PATH", "storage")) / "publication" / "receipts"
            attempt = reviewed_upload_attempt(receipt_root, upload)
        client, api, gateway = self._remote(session_id, state)
        # Broadcasts listed by this authenticated channel establish source
        # ownership before any candidate upload is allowed.
        owned = asyncio.run(client.list_live_broadcasts(broadcast_id=live_id))
        source_broadcast = next((row for row in owned if row.get("broadcast_id") == live_id), None)
        if (
            source_broadcast is None
            or source_broadcast.get("channel_id") != state["channel_id"]
            or (
                source_broadcast.get("life_cycle_status") != "complete"
                and not source_broadcast.get("actual_end")
            )
        ):
            raise ValueError(
                "source live is not a completed broadcast owned by the authenticated channel"
            )
        actual_start = source_broadcast.get("actual_start")
        if not actual_start:
            raise ValueError("source live has no actual_start timestamp to verify its session date")
        start = datetime.fromisoformat(actual_start.replace("Z", "+00:00"))
        # A live prepared on one day may go on air after midnight (America/Sao_Paulo): its
        # local start date is then the next day. That next day is accepted only for this same
        # live_id and only when the start is not earlier than the session's created_at (a
        # missing or naive created_at is read as UTC). Anything else keeps the refusal.
        if not start.tzinfo:
            raise ValueError("source live actual_start does not match the session local_date")
        start_day = start.astimezone(SAO_PAULO).date()
        session_day = date.fromisoformat(state["date"])
        try:
            created_raw = datetime.fromisoformat(
                str(state.get("created_at")).replace("Z", "+00:00")
            )
        except ValueError:
            created_raw = None
        if created_raw is not None and created_raw.tzinfo is None:
            created_raw = created_raw.replace(tzinfo=UTC)
        next_day_ok = (
            start_day == session_day + timedelta(days=1)
            and state.get("live_id") == live_id
            and created_raw is not None
            and start >= created_raw
        )
        if start_day != session_day and not next_day_ok:
            raise ValueError("source live actual_start does not match the session local_date")
        if reviewed:
            from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID
            from src.application.services.shorts_remote_inventory import reconcile_daily_short

            if state["channel_id"] == BERTO_EDITORIAL_CHANNEL_ID:
                retry_id = attempt["remote_video_id"] if attempt is not None else None
                inventory = asyncio.run(
                    reconcile_daily_short(
                        client,
                        channel_id=state["channel_id"],
                        source_live_id=live_id,
                        allowed_retry_id=retry_id,
                    )
                )
                self._snapshot(session_id, order_id, "inventory", inventory)
        verify_before_write()
        receipt = gateway.apply(upload, authorization=auth)
        verify_before_write()
        video_id = receipt.remote_video_id
        if receipt.processing_status != "succeeded":
            status = "PENDING_PROCESSING" if receipt.processing_status == "pending" else "PENDING"
            return {"status": status, "video_id": video_id, "reason": receipt.processing_status}
        if reviewed and receipt.readback_matches is not True:
            return {
                "status": "PENDING",
                "video_id": video_id,
                "reason": "UPLOAD_READBACK_UNVERIFIED",
            }
        remote = api.get_video(video_id)
        if (
            remote.get("channel_id") != state["channel_id"]
            or remote.get("source_sha256") != video_hash
            or not isinstance(remote.get("duration_seconds"), (int, float))
            or abs(remote["duration_seconds"] - expected_duration) > 2
        ):
            return {"status": "PENDING", "video_id": video_id, "reason": "REMOTE_MEDIA_MISMATCH"}
        if remote.get("privacy_status") != "private" and not self._visibility_matches(
            remote, package
        ):
            return {
                "status": "PENDING",
                "video_id": video_id,
                "reason": "UNEXPECTED_REMOTE_VISIBILITY",
            }
        self._snapshot(session_id, order_id, video_id, remote)
        snippet = {
            key: value
            for key, value in metadata.items()
            if key != "file_path" and value is not None
        }
        if not all(
            _readback_field_matches(remote.get("metadata", {}).get(key), value)
            for key, value in snippet.items()
        ):
            if remote.get("privacy_status") != "private":
                return {
                    "status": "PENDING",
                    "video_id": video_id,
                    "reason": "REMOTE_METADATA_MISMATCH",
                }
            patch = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                live_id,
                str(package["candidate_id"]),
                "update_metadata",
                (video_hash, source_hash),
                metadata_payload=snippet,
                order_id=order_id,
            )
            verify_before_write()
            patch_receipt = gateway.apply(patch, authorization=auth)
            verify_before_write()
            if not patch_receipt.readback_matches:
                return {
                    "status": "PENDING",
                    "video_id": video_id,
                    "reason": "REMOTE_METADATA_MISMATCH",
                }
        short_cover = None
        if thumbnail_policy == "custom":
            if _sha256(package["thumbnail_path"]) != package.get("thumbnail_sha256"):
                raise ValueError("thumbnail changed after review")
            thumb = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                live_id,
                str(package["candidate_id"]),
                "set_thumbnail",
                (video_hash, source_hash),
                thumbnail_sha256=package["thumbnail_sha256"],
                thumbnail_path=package["thumbnail_path"],
                order_id=order_id,
            )
            if package["kind"] == "shorts":
                # Spec 002 RF-09: a Short never depends on its cover (origins.md).
                # A refusal becomes a manual Studio task and publication goes on.
                verify_before_write()
                try:
                    applied = gateway.apply(thumb, authorization=auth).readback_matches
                    error = None if applied else SHORT_COVER_NOT_APPLIED
                except Exception as exc:  # API refusal (e.g. 403 on unverified channels)
                    applied, error = False, " ".join(f"{type(exc).__name__}: {exc}".split())[:300]
                verify_before_write()
                short_cover = (
                    {"applied": True}
                    if applied
                    else {
                        "applied": False,
                        "error": error,
                        "manual_task": "Definir a capa do Short no YouTube Studio "
                        f"(https://studio.youtube.com/video/{video_id}/edit) com {package['thumbnail_path']}.",
                    }
                )
            elif not gateway.apply(thumb, authorization=auth).readback_matches:
                return {"status": "PENDING", "video_id": video_id}
        if reviewed and short_cover is not None and not short_cover["applied"]:
            result = {
                "status": "PENDING_COVER",
                "video_id": video_id,
                "short_cover": short_cover,
                "format": "shorts",
                "privacy": "private",
            }
            state["candidates"][package["candidate_id"]]["result"] = result
            self.store.save(state)
            return result
        studio_results = []
        if package.get("studio_policy") != "manual":
            studio_results = self._run_studio(
                self._studio_operations(package),
                auth=auth,
                channel_id=state["channel_id"],
                video_id=video_id,
                ledger_operation="upload_private",
                target=record["target"],
            )
        if any(
            item.get("required") and item.get("status") != "VERIFIED" for item in studio_results
        ):
            return {"status": "PENDING_STUDIO", "video_id": video_id, "studio": studio_results}
        publish_at = package.get("publish_at")
        if publish_at:
            intent = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                live_id,
                str(package["candidate_id"]),
                "schedule_publish",
                (video_hash, source_hash),
                scheduled_publish_at_utc=publish_at,
                order_id=order_id,
            )
            expected = "SCHEDULED"
        elif package["final_privacy"] != "private":
            privacy = package["final_privacy"]
            intent = PublicationIntent(
                record["owner_order_hash"],
                state["channel_id"],
                live_id,
                str(package["candidate_id"]),
                "set_privacy",
                (video_hash, source_hash),
                privacy_status=privacy,
                order_id=order_id,
            )
            expected = "PUBLISHED" if privacy == "public" else "VERIFIED"
        else:
            intent = None
            expected = "VERIFIED"
        if (
            intent is not None
            and not self._visibility_matches(remote, package)
            and not gateway.apply(intent, authorization=auth).readback_matches
        ):
            return {"status": "PENDING", "video_id": video_id, "studio": studio_results}
        verify_before_write()
        if not self._visibility_matches(api.get_video(video_id), package):
            return {"status": "PENDING", "video_id": video_id, "studio": studio_results}
        result = {
            "status": expected,
            "video_id": video_id,
            "studio": studio_results,
            "thumbnail_policy": thumbnail_policy,
            "format": package["kind"],
            "remote_duration_seconds": remote["duration_seconds"],
        }
        if short_cover is not None:
            result["short_cover"] = short_cover
        if package.get("studio_policy") == "manual":
            result["manual_studio"] = {
                "edit_url": f"https://studio.youtube.com/video/{video_id}/edit",
                "related_video_id": live_id if package["kind"] == "shorts" else None,
            }
        row = state.get("candidates", {}).get(str(package["candidate_id"]))
        if row is not None:
            row["result"] = result
            self.store.save(state)
        self.ledger.finalize(order_id)
        return result

    def register_studio_resume(self, *, session_id: str, candidate_id: str) -> str:
        state = self._session(session_id)
        row = state["candidates"].get(candidate_id, {})
        if str(row.get("order_id", "")).startswith("short-review-"):
            raise ValueError("private reviewed Short cannot authorize Studio extras")
        target = self._studio_resume_target(row)
        previous_order, raw = self.ledger.load_package(row["order_id"])
        package = json.loads(raw)
        self._verify_package_session(package, state)
        if (
            previous_order["target"] != candidate_id
            or "publish" not in previous_order["operations"]
            or package.get("candidate_id") != candidate_id
            or package.get("live_id") != state.get("live_id")
        ):
            raise ValueError("A publicação original não corresponde a este candidato.")
        return self._register(
            state=state,
            target=target,
            operations={"studio_extras"},
            path=Path(previous_order["package_path"]),
            digest=previous_order["payload_sha256"],
        )

    def resume_studio(self, *, session_id: str, order_id: str) -> dict:
        state = self._session(session_id)
        record, raw = self.ledger.load_package(order_id)
        package = json.loads(raw)
        if package.get("review_order_id"):
            raise ValueError("private reviewed Short cannot authorize Studio extras")
        self._verify_package_session(package, state)
        row = state["candidates"].get(package.get("candidate_id"), {})
        video_id = self._studio_resume_target(row)
        if record["operations"] != ["studio_extras"] or record["target"] != video_id:
            raise ValueError("A ordem do Studio não corresponde ao vídeo publicado.")
        auth = self.ledger.authorization_for(order_id)
        self.ledger.check(
            auth, channel_id=state["channel_id"], operation="studio_extras", target=video_id
        )
        prior_result = row["result"]
        if not isinstance(prior_result, dict):
            raise ValueError("stored Studio result must be an object")
        verified = {
            step["operation"]: step
            for step in prior_result.get("studio", [])
            if step.get("status") == "VERIFIED"
        }
        planned = [
            step for step in self._studio_operations(package) if step.get("operation") != "trim"
        ]
        remaining = [step for step in planned if step["operation"] not in verified]
        if not remaining:
            self.ledger.finalize(order_id)
            return prior_result
        _, api, _ = self._remote(session_id, state)
        remote = api.get_video(video_id)
        if remote.get("channel_id") != state["channel_id"] or remote.get(
            "source_sha256"
        ) != package.get("video_sha256"):
            raise ValueError("O vídeo remoto diverge do recibo original da publicação.")
        self._snapshot(session_id, order_id, video_id, remote)
        steps = self._run_studio(
            remaining,
            auth=auth,
            channel_id=state["channel_id"],
            video_id=video_id,
            ledger_operation="studio_extras",
            target=video_id,
        )
        updated = {**verified, **{step["operation"]: step for step in steps}}
        result = {**prior_result, "studio": [updated[step["operation"]] for step in planned]}
        row["result"] = result
        self.store.save(state)
        if all(step["status"] == "VERIFIED" for step in result["studio"]):
            self.ledger.finalize(order_id)
        return result

    @staticmethod
    def _studio_resume_target(row: dict) -> str:
        result = row.get("result") or {}
        video_id = result.get("video_id") or ""
        if (
            result.get("status") not in {"VERIFIED", "PUBLISHED", "SCHEDULED"}
            or not VIDEO_ID.fullmatch(video_id)
            or not row.get("order_id")
        ):
            raise ValueError("A retomada do Studio exige um candidato com publicação verificada.")
        return video_id

    @staticmethod
    def _studio_operations(package: dict) -> list[dict]:
        from src.application.services.daily_studio import plan_daily_studio

        specification = package.get("studio") or {}
        if isinstance(specification, list):
            return specification
        operations = plan_daily_studio(
            kind="short" if package["kind"] == "shorts" else "video",
            live_id=specification.get("related_video_id", package.get("live_id")),
            required=specification.get("required", ()),
        )
        for operation in operations:
            operation["payload"].update(
                specification.get("payload", {}).get(operation["operation"], {})
            )
            if "human_confirmation" in operation["payload"]:
                operation["human_confirmation"] = operation["payload"]["human_confirmation"]
        return operations

    def _snapshot(self, session_id: str, order_id: str, video_id: str, state: dict) -> None:
        path = self.store.directory(session_id) / "snapshots" / f"{order_id}-{video_id}.json"
        if not path.exists():
            write_json(path, state)

    @staticmethod
    def _validate_media(package: dict) -> float:
        qc = package["report"].get("quality") or {}
        probe = qc.get("ffprobe") or {}
        duration = probe.get("duration_seconds")
        if (
            qc.get("passed") is not True
            or not isinstance(duration, (int, float))
            or not 0 < duration < float("inf")
            or (package["kind"] == "shorts" and not SHORT_MIN <= duration <= SHORT_MAX)
            or (package["kind"] == "cuts" and not CUT_MIN <= duration <= CUT_MAX)
            or (package["kind"] == "gameplay" and duration > _gameplay_limit(package))
            or not probe.get("has_audio")
        ):
            raise ValueError("A mídia preparada não passou na verificação de áudio e duração.")
        if package["kind"] == "shorts":
            if not package.get("existing_video_id"):
                from src.application.services.shorts_editorial_gate import short_review_reasons

                reasons = short_review_reasons(package)
                if reasons:
                    raise ValueError("REVIEW_REQUIRED: " + " ".join(reasons))
            width, height = probe.get("width", 0), probe.get("height", 0)
            if not height or abs(width / height - 9 / 16) > 0.01:
                raise ValueError("O Short renderizado não tem proporção 9:16.")
        return duration

    @staticmethod
    def _visibility_matches(remote: dict, package: dict) -> bool:
        publish_at = package.get("publish_at")
        if not publish_at:
            return remote.get("privacy_status") == package["final_privacy"] and not remote.get(
                "scheduled_publish_at_utc"
            )
        actual = remote.get("scheduled_publish_at_utc")
        if remote.get("privacy_status") != "private" or not actual:
            return False
        return datetime.fromisoformat(actual.replace("Z", "+00:00")) == datetime.fromisoformat(
            publish_at
        )


__all__ = ["DailyPublication"]
