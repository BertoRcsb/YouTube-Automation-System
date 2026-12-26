"""Verify exact-version owner editorial approval; never sign or publish.

The separately trusted reviewer broker owns the signing key.  This module
does not establish that a person actually watched a video; its trust boundary
is the configured public key, not caller-controlled JSON or a reviewer name.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from src.infrastructure.file_locks import locked
from src.infrastructure.video.ffprobe import FFProbeWrapper


class ShortsReviewError(ValueError):
    """Fail-closed editorial authorization error."""


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def package_digest(package: dict[str, Any]) -> str:
    return hashlib.sha256(
        canonical_bytes({k: v for k, v in package.items() if k != "review_proof"})
    ).hexdigest()


def _hash_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ShortsReviewError(reason)


def _artifact(package: dict[str, Any], name: str) -> Path:
    path = Path(package[f"{name}_path"])
    _require(path.is_absolute() and path.is_file(), f"{name} artifact missing")
    _require(path.resolve() == path, f"{name} path must be canonical")
    declared = package[f"{name}_sha256"]
    _require(isinstance(declared, str) and _hash_file(path) == declared, f"{name} hash mismatch")
    return path


def _number(value: Any) -> float:
    _require(type(value) in (float, int) and math.isfinite(value), "invalid numeric evidence")
    return float(value)


def _rect(value: Any, width: int, height: int) -> tuple[int, int, int, int]:
    _require(isinstance(value, dict), "missing rectangle")
    coordinates = tuple(value.get(k) for k in ("x", "y", "width", "height"))
    _require(all(type(v) is int for v in coordinates), "invalid rectangle")
    x, y, w, h = coordinates
    _require(
        x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= width and y + h <= height,
        "rectangle outside frame",
    )
    return x, y, w, h


def _validate_media(package: dict[str, Any], claims: dict[str, Any]) -> None:
    source = _artifact(package, "source")
    render = _artifact(package, "video")
    _artifact(package, "thumbnail")
    _require(package["kind"] == "shorts", "not a Shorts package")
    _require(
        all(
            isinstance(package.get(k), str) and package[k].strip()
            for k in ("title", "description", "channel_id", "session_id", "live_id", "candidate_id")
        ),
        "missing identity or metadata",
    )
    _require(
        isinstance(package.get("tags"), list) and all(isinstance(t, str) for t in package["tags"]),
        "invalid tags",
    )
    _require(package.get("thumbnail_policy") == "custom", "reviewed cover required")
    _require(package.get("final_privacy") in {"private", "unlisted", "public"}, "invalid privacy")
    src = FFProbeWrapper.probe_video(str(source))
    out = FFProbeWrapper.probe_video(str(render))
    _require(min(src.width, src.height) >= 1080, "source below native 1080p")
    _require((out.width, out.height) == (1080, 1920) and out.has_audio, "invalid render format")
    _require(3 <= out.duration_seconds <= 180, "duration outside 180 seconds")
    _require(abs(out.fps - min(src.fps, 60.0)) <= 0.5, "source cadence mismatch")
    editorial = claims["editorial"]
    _require(
        all(
            editorial.get(k) is True
            for k in (
                "source_playback_complete",
                "render_playback_complete",
                "standalone",
                "factual_title",
                "mobile_legible",
                "audio_intelligible",
                "narrative_complete",
                "text_clear_of_action",
            )
        ),
        "integral human review incomplete",
    )
    _require(
        all(
            isinstance(editorial.get(k), str) and editorial[k].strip()
            for k in ("opening_evidence", "context_evidence", "payoff_evidence")
        ),
        "missing narrative evidence",
    )
    if out.duration_seconds > 60:
        _require(editorial.get("extended_montage") is True, "extended montage not authorized")
    segments = package["timeline"]
    _require(isinstance(segments, list) and bool(segments), "missing timeline")
    if out.duration_seconds > 60:
        _require(len(segments) >= 2, "extended montage requires multiple segments")
    previous_end = 0.0
    last_source_end = 0.0
    for segment in segments:
        start, end = (_number(segment[k]) for k in ("source_start", "source_end"))
        begin, finish = (_number(segment[k]) for k in ("render_start", "render_end"))
        _require(
            0 <= start < end <= src.duration_seconds and start >= last_source_end,
            "invalid source timeline",
        )
        _require(
            abs(begin - previous_end) <= 0.05
            and finish > begin
            and abs((end - start) - (finish - begin)) <= 0.05,
            "invalid render timeline",
        )
        _, _, cw, ch = _rect(segment["source_crop"], src.width, src.height)
        gx, gy, gw, gh = _rect(segment["gameplay_rect"], out.width, out.height)
        _require(
            gw <= cw and gh <= ch and abs(gw / gh - cw / ch) <= 0.005,
            "gameplay stretched or upscaled",
        )
        mode = segment["layout_mode"]
        if mode in {"native_vertical", "native_crop"}:
            _require((gw, gh) == (1080, 1920) and gx == gy == 0, "native vertical geometry missing")
            if mode == "native_vertical":
                _require((cw, ch) == (src.width, src.height), "native vertical cannot crop")
        elif mode == "honest_composite":
            _require(
                src.width > src.height
                and gw > gh
                and gw >= 864
                and editorial.get("composite_authorized") is True,
                "horizontal composite not authorized",
            )
            if (cw, ch) != (src.width, src.height):
                _require(
                    editorial.get("composite_crop_reviewed") is True, "composite crop not reviewed"
                )
            overlays = segment["text_rects"]
            _require(
                isinstance(overlays, list) and len(overlays) == 2,
                "composite requires title and branding",
            )
            roles = set()
            for overlay in overlays:
                role = overlay["role"]
                _require(
                    role in {"title", "branding"} and role not in roles,
                    "composite requires title and branding",
                )
                roles.add(role)
                _require(
                    isinstance(overlay.get("text"), str) and bool(overlay["text"].strip()),
                    "composite text missing",
                )
                tx, ty, tw, th = _rect(overlay, out.width, out.height)
                _require(
                    tx + tw <= gx or gx + gw <= tx or ty + th <= gy or gy + gh <= ty,
                    "text overlaps gameplay",
                )
                _require(
                    (role == "title" and ty + th <= gy) or (role == "branding" and ty >= gy + gh),
                    "composite text in wrong band",
                )
            _require(
                editorial.get("composite_text_verified") is True,
                "composite title/branding not visually verified",
            )
        else:
            raise ShortsReviewError("unrecognized layout mode")
        previous_end, last_source_end = finish, end
    _require(abs(previous_end - out.duration_seconds) <= 0.1, "timeline duration mismatch")


def verify_and_claim(
    package: dict[str, Any],
    *,
    order_id: str,
    expected_channel_id: str,
    expected_session_id: str,
    expected_live_id: str,
    expected_candidate_id: str,
    expected_operations: frozenset[str],
    expected_destination: str,
    expected_privacy: str,
    expected_publish_at: str | None,
    public_key_path: Path | None,
    claims_dir: Path,
) -> str:
    """Verify signed claims and artifacts, atomically bind nonce to this order.

    Public key and claims_dir must come from trusted operator config, never
    the package. Same order can resume only within TTL; other orders cannot
    consume this nonce. Local root/same-UID compromise is out of scope.
    Caller must preserve exact verified bytes through the operation (TOCTOU).
    """
    try:
        _require(public_key_path is not None, "trusted review key not configured")
        assert public_key_path is not None
        key = Ed25519PublicKey.from_public_bytes(public_key_path.read_bytes())
        proof = package["review_proof"]
        claims = proof["claims"]
        signature = base64.b64decode(proof["signature"], validate=True)
        try:
            key.verify(signature, canonical_bytes(claims))
        except InvalidSignature as exc:
            raise ShortsReviewError("invalid review signature") from exc
        digest = package_digest(package)
        _require(
            claims["schema_version"] == 1
            and claims["decision"] == "APPROVED"
            and claims["package_sha256"] == digest,
            "review package mismatch",
        )
        for field, expected in (
            ("channel_id", expected_channel_id),
            ("session_id", expected_session_id),
            ("live_id", expected_live_id),
            ("candidate_id", expected_candidate_id),
        ):
            _require(
                bool(expected) and package[field] == claims[field] == expected,
                f"review {field} mismatch",
            )
        _require(
            claims["operations"] == sorted(expected_operations) and bool(expected_operations),
            "review operations mismatch",
        )
        _require(
            claims["destination"] == expected_destination
            and expected_destination in {"youtube_short", "instagram_reel"},
            "review destination mismatch",
        )
        _require(claims["order_id"] == order_id and bool(order_id), "review order mismatch")
        _require(
            all(
                isinstance(claims.get(k), str) and claims[k].strip()
                for k in ("reviewer_id", "approval_message_id")
            ),
            "missing human approval identity",
        )
        _require(
            expected_privacy in {"private", "unlisted", "public"}
            and claims["privacy"] == package["final_privacy"] == expected_privacy,
            "review privacy mismatch",
        )
        _require(
            claims["publish_at"] == package.get("publish_at") == expected_publish_at,
            "review schedule mismatch",
        )
        if expected_publish_at is not None:
            planned = datetime.fromisoformat(expected_publish_at)
            _require(planned.utcoffset() == timedelta(0), "review schedule must be UTC")
        now = datetime.now(UTC)
        issued = datetime.fromisoformat(claims["issued_at"])
        expires = datetime.fromisoformat(claims["expires_at"])
        _require(
            issued.tzinfo is not None
            and expires.tzinfo is not None
            and issued <= now < expires <= issued + timedelta(hours=2),
            "review expired or invalid TTL",
        )
        nonce = claims["nonce"]
        _require(
            isinstance(nonce, str) and bool(re.fullmatch(r"[a-f0-9]{64}", nonce)),
            "invalid review nonce",
        )
        _validate_media(package, claims)
        claims_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "order_id": order_id,
            "package_sha256": digest,
            "claims_sha256": hashlib.sha256(canonical_bytes(claims)).hexdigest(),
        }
        receipt = claims_dir / f"{nonce}.json"
        with (claims_dir / ".lock").open("a+b") as handle, locked(handle):
            _require(datetime.now(UTC) < expires, "review expired before claim")
            if receipt.exists():
                _require(
                    json.loads(receipt.read_bytes()) == record, "review nonce already consumed"
                )
            else:
                # Durable atomic commit under the same cross-platform lock.
                with tempfile.NamedTemporaryFile(dir=claims_dir, delete=False) as out:
                    temp = Path(out.name)
                    out.write(canonical_bytes(record))
                    out.flush()
                    os.fsync(out.fileno())
                try:
                    os.replace(temp, receipt)
                finally:
                    temp.unlink(missing_ok=True)
        return digest
    except ShortsReviewError:
        raise
    except Exception as exc:
        raise ShortsReviewError("invalid or unavailable review evidence") from exc
