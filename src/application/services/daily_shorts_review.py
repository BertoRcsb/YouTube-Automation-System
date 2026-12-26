"""Explicit local Shorts review workflow; remote publication never automatic."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image

from src.application.services.daily_session_store import (
    SAO_PAULO,
    SESSION_ID,
    VIDEO_ID,
    DailySessionStore,
    read_json,
    write_json,
)
from src.application.services.daily_short_capacity import (
    BERTO_EDITORIAL_CHANNEL_ID,
    reserve_imported_short,
)
from src.application.services.shorts_review_authority import (
    ShortsReviewError,
    canonical_bytes,
    package_digest,
    verify_and_claim,
)
from src.infrastructure.video.ffprobe import FFProbeWrapper

PRIVATE_OPS = frozenset({"publish", "metadata", "thumbnail"})


def _hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _check(ok: bool, reason: str) -> None:
    if not ok:
        raise ShortsReviewError(reason)


def _settings() -> tuple[Path, Path]:
    raw_key = os.getenv("SHORTS_REVIEW_PUBLIC_KEY")
    raw_root = os.getenv("SHORTS_REVIEW_AUTHORITY_ROOT")
    _check(bool(raw_key and raw_root), "trusted review authority not configured")
    key, root = Path(str(raw_key)), Path(str(raw_root))
    _check(
        key.is_absolute()
        and root.is_absolute()
        and key.is_file()
        and root.is_dir()
        and key.resolve() == key
        and root.resolve() == root,
        "invalid trusted review configuration",
    )
    return key, root


def _order_path(store: DailySessionStore, session_id: str, order_id: str) -> Path:
    _check(bool(re.fullmatch(r"short-review-[a-f0-9]{32}", order_id)), "invalid review order ID")
    return store.directory(session_id) / "short-review" / order_id


def _source(store: DailySessionStore, session_id: str, package: dict[str, Any]) -> dict[str, Any]:
    state = store.load(session_id)
    _check(
        bool(state.get("ended_at")) and bool(VIDEO_ID.fullmatch(str(state.get("live_id", "")))),
        "a registered ended source session is required",
    )
    for field, expected in (
        ("channel_id", state["channel_id"]),
        ("session_id", session_id),
        ("run_id", state["run_id"]),
        ("local_date", state["date"]),
        ("live_id", state["live_id"]),
    ):
        _check(package.get(field) == expected, f"source session {field} mismatch")
    original = state.get("source") or {}
    _check(
        bool(original.get("path") and original.get("sha256"))
        and package.get("source_path") == original.get("path")
        and package.get("source_sha256") == original.get("sha256"),
        "source must match the registered recording",
    )
    path = Path(original["path"])
    _check(
        path.is_file() and path.resolve() == path and _hash(path) == original["sha256"],
        "registered source bytes changed",
    )
    _check(
        package.get("kind") == "shorts"
        and isinstance(package.get("candidate_id"), str)
        and bool(SESSION_ID.fullmatch(package["candidate_id"])),
        "invalid Short candidate",
    )
    _check(
        package.get("final_privacy") == "private"
        and package.get("publish_at") is None
        and not package.get("existing_video_id")
        and package.get("studio_policy") == "manual"
        and package.get("thumbnail_policy") == "custom",
        "review upload must be private only",
    )
    requested = state.get("context", {}).get("owner_segments") or []
    if requested:
        _check(
            all(
                any(
                    window["start_s"]
                    <= segment["source_start"]
                    < segment["source_end"]
                    <= window["end_s"]
                    for window in requested
                )
                for segment in package["timeline"]
            ),
            "montage timeline exceeds owner-selected source segments",
        )
    return state


def _manifest_fields(package: dict[str, Any], *, include_report: bool = False) -> None:
    allowed = {
        "kind",
        "candidate_id",
        "channel_id",
        "session_id",
        "run_id",
        "local_date",
        "live_id",
        "source_path",
        "source_sha256",
        "video_path",
        "video_sha256",
        "thumbnail_path",
        "thumbnail_sha256",
        "thumbnail_policy",
        "title",
        "description",
        "tags",
        "category_id",
        "default_language",
        "default_audio_language",
        "timeline",
        "final_privacy",
        "publish_at",
        "studio_policy",
    }
    if include_report:
        allowed.add("report")
    _check(package.keys() <= allowed, "import contains unrecognized or runtime state fields")


def _import_candidate(
    store: DailySessionStore, session_id: str, manifest_path: Path
) -> dict[str, Any]:
    """Import real external render into an existing session, never adopt a live."""
    package = read_json(manifest_path)
    _manifest_fields(package)
    candidate = package.get("candidate_id")
    with store.lock(session_id):
        state = _source(store, session_id, package)
        _check(candidate not in state["candidates"], "candidate already exists")
        _check(
            not any(r.get("kind") == "shorts" for r in state["candidates"].values()),
            "existing Short requires reconciliation",
        )
        target = store.directory(session_id) / "review-imports" / str(candidate)
        _check(
            target.resolve() == target.absolute()
            and target.resolve().is_relative_to(store.directory(session_id).resolve()),
            "review import staging path is not canonical",
        )
        target.mkdir(parents=True, exist_ok=False)
        try:
            for field in ("video", "thumbnail"):
                source = Path(package[f"{field}_path"])
                _check(
                    source.is_file()
                    and source.resolve() == source
                    and _hash(source) == package[f"{field}_sha256"],
                    f"{field} artifact mismatch",
                )
                dest = target / (field + source.suffix.lower())
                shutil.copyfile(source, dest)
                _check(_hash(dest) == package[f"{field}_sha256"], f"{field} copy mismatch")
                dest.chmod(0o444)
                package[f"{field}_path"] = str(dest.resolve())
            with Image.open(package["thumbnail_path"]) as image:
                _check(
                    image.format in {"JPEG", "PNG"} and image.width > 0 and image.height > 0,
                    "invalid reviewed cover image",
                )
                image.verify()
            video = package["video_path"]
            probe = FFProbeWrapper.probe_video(video)
            _check(
                (probe.width, probe.height) == (1080, 1920)
                and probe.has_audio
                and 3 <= probe.duration_seconds <= 180,
                "render format failed",
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-xerror",
                    "-nostdin",
                    "-i",
                    video,
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-f",
                    "null",
                    "-",
                ],
                check=True,
                timeout=600,
                capture_output=True,
            )
            package["report"] = {
                "status": "REVIEW_REQUIRED",
                "quality": {"passed": True, "ffprobe": asdict(probe)},
            }
            write_json(target / "candidate.json", package)
            state["candidates"][candidate] = package
            store.save(state)
            return package
        except Exception:
            # Keep evidence; do not silently reuse or delete an incomplete import.
            raise


def import_candidate(
    store: DailySessionStore, session_id: str, manifest_path: Path
) -> dict[str, Any]:
    manifest = read_json(manifest_path)
    _manifest_fields(manifest)
    _source(store, session_id, manifest)
    if store.channel_id != BERTO_EDITORIAL_CHANNEL_ID:
        return _import_candidate(store, session_id, manifest_path)

    def prepare() -> dict[str, Any]:
        candidate = _import_candidate(store, session_id, manifest_path)
        return {
            "session_id": session_id,
            "formats": {"shorts": {"status": "REVIEW_REQUIRED", "candidates": [candidate]}},
        }

    result = reserve_imported_short(store, session_id, prepare)
    rows = result.get("formats", {}).get("shorts", {}).get("candidates", [])
    _check(
        len(rows) == 1
        and rows[0]["candidate_id"] == manifest.get("candidate_id")
        and rows[0]["video_sha256"] == manifest.get("video_sha256"),
        "daily Short reservation unavailable or requires reconciliation",
    )
    return dict(rows[0])


def _row_match(state: dict[str, Any], package: dict[str, Any]) -> None:
    row = state["candidates"].get(package["candidate_id"])
    _check(isinstance(row, dict), "Short is not registered in the session")
    _check(not row.get("existing_video_id"), "existing video is not a new Short")
    fields = (
        "kind",
        "candidate_id",
        "channel_id",
        "session_id",
        "run_id",
        "local_date",
        "live_id",
        "source_path",
        "source_sha256",
        "video_path",
        "video_sha256",
        "thumbnail_path",
        "thumbnail_sha256",
        "thumbnail_policy",
        "title",
        "description",
        "tags",
        "category_id",
        "default_language",
        "default_audio_language",
        "timeline",
        "final_privacy",
        "publish_at",
        "studio_policy",
    )
    for name in fields:
        _check(row.get(name) == package.get(name), f"registered candidate {name} mismatch")
    _check(
        Path(package["video_path"]).parent == Path(package["thumbnail_path"]).parent,
        "review artifacts are not in the same staged directory",
    )

    _check(
        row.get("order_id") in (None, package.get("review_order_id")),
        "candidate already has another order",
    )


def _capacity(store: DailySessionStore, state: dict[str, Any], package: dict[str, Any]) -> None:
    if store.channel_id != BERTO_EDITORIAL_CHANNEL_ID:
        return
    day = datetime.now(SAO_PAULO).date().isoformat()
    path = store.root / ".daily-short-capacity.json"
    _check(path.is_file(), "daily Short capacity requires reconciliation")
    # Canonical writer atomically replaces the ledger while holding capacity
    # lock, then session lock; acquiring that lock here (inside confirm
    # session lock) would invert lock order. Read one complete version.
    ledger = read_json(path)
    _check(
        ledger.get("version") == 1 and isinstance(ledger.get("channels"), dict),
        "daily Short capacity ledger invalid",
    )
    claims = ledger["channels"].get(store.channel_id)
    _check(isinstance(claims, dict), "daily Short capacity ledger invalid")
    claim = claims.get(day) or {}
    _check(
        not claim.get("uncertain")
        and claim.get("session_id") == state["session_id"]
        and claim.get("candidate_id") == package["candidate_id"]
        and claim.get("video_sha256") == package["video_sha256"]
        and claim.get("video_path") == package["video_path"]
        and claim.get("owner_segments") == (state.get("context", {}).get("owner_segments") or []),
        "daily Short capacity requires exact reserved candidate",
    )


def _stage_path(store: DailySessionStore, session_id: str, package: dict[str, Any]) -> None:
    session = store.directory(session_id).resolve()
    stage = session / "review-imports" / package["candidate_id"]
    _check(
        stage.resolve() == stage
        and stage.is_dir()
        and Path(package["video_path"]).parent == stage
        and Path(package["thumbnail_path"]).parent == stage,
        "review requires canonical staged imported artifacts",
    )


def prepare_review(
    store: DailySessionStore, session_id: str, manifest_path: Path
) -> dict[str, Any]:
    """Freeze exact candidate package and create an unsigned expiring challenge."""
    package = read_json(manifest_path)
    _manifest_fields(package, include_report=True)
    _check(
        "review_proof" not in package and "review_order_id" not in package,
        "prepare requires an unsigned package",
    )
    with store.lock(session_id):
        state = _source(store, session_id, package)
        _row_match(state, package)
        _stage_path(store, session_id, package)
        for name in ("video", "thumbnail"):
            path = Path(package[f"{name}_path"])
            _check(
                path.is_file()
                and path.resolve() == path
                and _hash(path) == package[f"{name}_sha256"],
                f"{name} hash mismatch",
            )
        order_id = "short-review-" + secrets.token_hex(16)
        directory = _order_path(store, session_id, order_id)
        directory.mkdir(parents=True, exist_ok=False)
        runtime_fields = {
            "review_order_id",
            "review_proof",
            "order_id",
            "result",
            "release",
            "existing_package_path",
            "existing_order_id",
            "video_id",
            "studio",
        }
        _check(not runtime_fields.intersection(package), "review package contains runtime state")
        package["review_order_id"] = order_id
        # This status is merely preparation; default short gate still rejects it.
        package["report"] = {**package.get("report", {}), "status": "READY_FOR_REVIEW"}
        now = datetime.now(UTC)
        challenge = {
            "schema_version": 1,
            "package_sha256": package_digest(package),
            "order_id": order_id,
            "nonce": secrets.token_hex(32),
            "channel_id": state["channel_id"],
            "session_id": session_id,
            "live_id": state["live_id"],
            "candidate_id": package["candidate_id"],
            "owner_segments": state.get("context", {}).get("owner_segments") or [],
            "operations": sorted(PRIVATE_OPS),
            "destination": "youtube_short",
            "privacy": "private",
            "publish_at": None,
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=2)).isoformat(),
        }
        write_json(directory / "unsigned.json", package)
        write_json(directory / "challenge.json", challenge)
        return {**challenge, "package_path": str(directory / "unsigned.json")}


def verified_review(
    store: DailySessionStore, session_id: str, order_id: str, package: dict[str, Any]
) -> str:
    """Validate reservation, exact challenge, signature and local source before any remote use."""
    key, root = _settings()
    state = _source(store, session_id, package)
    _row_match(state, package)
    _stage_path(store, session_id, package)

    _capacity(store, state, package)
    directory = _order_path(store, session_id, order_id)
    challenge = read_json(directory / "challenge.json")
    unsigned = read_json(directory / "unsigned.json")
    _check(
        challenge.get("owner_segments") == (state.get("context", {}).get("owner_segments") or []),
        "owner-selected source segments changed after review",
    )

    _check(
        package.get("review_order_id") == order_id
        and package_digest(package) == package_digest(unsigned) == challenge["package_sha256"],
        "review challenge package mismatch",
    )
    proof = package.get("review_proof") or {}
    claims = proof.get("claims") or {}
    for field, value in challenge.items():
        if field not in {"issued_at", "expires_at"}:
            _check(claims.get(field) == value, f"review challenge {field} mismatch")
    _check(
        datetime.fromisoformat(challenge["issued_at"])
        <= datetime.fromisoformat(claims["issued_at"])
        and datetime.fromisoformat(claims["expires_at"])
        <= datetime.fromisoformat(challenge["expires_at"]),
        "review challenge lifetime mismatch",
    )
    return verify_and_claim(
        package,
        order_id=order_id,
        expected_channel_id=state["channel_id"],
        expected_session_id=session_id,
        expected_live_id=state["live_id"],
        expected_candidate_id=package["candidate_id"],
        expected_operations=PRIVATE_OPS,
        expected_destination="youtube_short",
        expected_privacy="private",
        expected_publish_at=None,
        public_key_path=key,
        claims_dir=root / "claims",
    )


def confirm_review(
    store: DailySessionStore, session_id: str, order_id: str, proof_path: Path
) -> str:
    from src.application.services.daily_publication import DailyPublication

    with store.lock(session_id):
        directory = _order_path(store, session_id, order_id)
        package = read_json(directory / "unsigned.json")
        package["review_proof"] = read_json(proof_path)
        verified_review(store, session_id, order_id, package)
        approved = directory / "approved.json"
        if approved.exists():
            _check(
                canonical_bytes(read_json(approved)) == canonical_bytes(package),
                "approved package is immutable",
            )
        else:
            write_json(approved, package)
        publication = DailyPublication(store=store)
        actual = publication.register_candidate(
            channel_id=store.channel_id,
            session_id=session_id,
            live_id=package["live_id"],
            package_path=str(approved),
            review_order_id=order_id,
        )
        state = store.load(session_id)
        state["candidates"][package["candidate_id"]]["order_id"] = actual
        store.save(state)
        return actual
