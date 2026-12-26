"""Real Ed25519, media, probe and claim ledger; not human/remote evidence."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image, ImageDraw, ImageFont

from src.application.services.shorts_review_authority import (
    ShortsReviewError,
    canonical_bytes,
    package_digest,
    verify_and_claim,
)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_real_composite_review_and_nonce_claim(tmp_path: Path) -> None:
    source, video, thumbnail = (
        tmp_path / name for name in ("source.mp4", "short.mp4", "cover.png")
    )
    overlay = tmp_path / "overlay.png"
    canvas = Image.new("RGBA", (1080, 1920))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=50)
    draw.text((100, 100), "Test", font=font, fill="white")
    draw.text((100, 1500), "Brand", font=font, fill="white")
    canvas.save(overlay)
    commands = [
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=1920x1080:r=60:d=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "2",
            "-c:a",
            "aac",
            str(source),
        ],
        [
            "-i",
            str(source),
            "-i",
            str(overlay),
            "-filter_complex",
            "[0:v]crop=1440:1080:240:0,scale=1080:810,pad=1080:1920:0:555:black[base];[base][1:v]overlay[out]",
            "-map",
            "[out]",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "2",
            "-c:a",
            "aac",
            str(video),
        ],
        ["-i", str(video), "-frames:v", "1", "-threads", "1", str(thumbnail)],
    ]
    for command in commands:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", *command], check=True, timeout=60
        )
    with Image.open(thumbnail) as frame:
        rgb = frame.convert("RGB")
        assert max(rgb.getpixel((20, 20))) < 20
        assert max(rgb.getpixel((20, 1800))) < 20
        assert max(max(pixel) for pixel in rgb.crop((100, 100, 400, 200)).getdata()) > 180
        assert max(max(pixel) for pixel in rgb.crop((100, 1500, 400, 1600)).getdata()) > 180
        assert max(max(pixel) for pixel in rgb.crop((0, 555, 1080, 1365)).getdata()) > 180
    key = Ed25519PrivateKey.generate()
    pub = tmp_path / "public.key"
    pub.write_bytes(key.public_key().public_bytes_raw())
    package = {
        "kind": "shorts",
        "title": "Real local test",
        "description": "Synthetic test pattern",
        "tags": ["test"],
        "thumbnail_policy": "custom",
        "channel_id": "test-channel",
        "session_id": "test-session",
        "live_id": "test-live",
        "candidate_id": "test-candidate",
        "final_privacy": "private",
        "source_path": str(source.resolve()),
        "source_sha256": _hash(source),
        "video_path": str(video.resolve()),
        "video_sha256": _hash(video),
        "thumbnail_path": str(thumbnail.resolve()),
        "thumbnail_sha256": _hash(thumbnail),
        "timeline": [
            {
                "source_start": 0,
                "source_end": 3,
                "render_start": 0,
                "render_end": 3,
                "source_crop": {"x": 240, "y": 0, "width": 1440, "height": 1080},
                "gameplay_rect": {"x": 0, "y": 555, "width": 1080, "height": 810},
                "layout_mode": "honest_composite",
                "text_rects": [
                    {
                        "role": "title",
                        "text": "Test",
                        "x": 100,
                        "y": 100,
                        "width": 300,
                        "height": 100,
                    },
                    {
                        "role": "branding",
                        "text": "Brand",
                        "x": 100,
                        "y": 1500,
                        "width": 300,
                        "height": 100,
                    },
                ],
            }
        ],
    }
    now = datetime.now(UTC)
    claims = {
        "schema_version": 1,
        "decision": "APPROVED",
        "channel_id": "test-channel",
        "session_id": "test-session",
        "live_id": "test-live",
        "candidate_id": "test-candidate",
        "operations": ["publish"],
        "destination": "youtube_short",
        "privacy": "private",
        "publish_at": None,
        "order_id": "test-order",
        "reviewer_id": "synthetic-fixture-reviewer",
        "approval_message_id": "test-only",
        "nonce": secrets.token_hex(32),
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
        "editorial": {
            "source_playback_complete": True,
            "render_playback_complete": True,
            "standalone": True,
            "factual_title": True,
            "mobile_legible": True,
            "audio_intelligible": True,
            "narrative_complete": True,
            "text_clear_of_action": True,
            "opening_evidence": "test pattern",
            "context_evidence": "test pattern",
            "payoff_evidence": "test pattern",
            "composite_authorized": True,
            "composite_crop_reviewed": True,
            "composite_text_verified": True,
        },
    }

    def sign() -> None:
        claims["package_sha256"] = package_digest(package)
        package["review_proof"] = {
            "claims": claims,
            "signature": base64.b64encode(key.sign(canonical_bytes(claims))).decode(),
        }

    def verify(order: str = "test-order", key_path: Path | None = pub) -> str:
        return verify_and_claim(
            package,
            order_id=order,
            expected_channel_id="test-channel",
            expected_session_id="test-session",
            expected_live_id="test-live",
            expected_candidate_id="test-candidate",
            expected_operations=frozenset({"publish"}),
            expected_destination="youtube_short",
            expected_privacy="private",
            expected_publish_at=None,
            public_key_path=key_path,
            claims_dir=tmp_path / "claims",
        )

    sign()
    with pytest.raises(ShortsReviewError, match="trusted review key"):
        verify(key_path=None)
    assert verify() == package_digest(package)
    assert verify() == package_digest(package)
    with pytest.raises(ShortsReviewError, match="review order mismatch"):
        verify("other")
    claims["order_id"] = "other"
    sign()
    with pytest.raises(ShortsReviewError, match="nonce already consumed"):
        verify("other")
    claims["order_id"] = "test-order"
    sign()
    package["title"] = "tampered"
    with pytest.raises(ShortsReviewError, match="review package mismatch"):
        verify()
    package["title"] = "Real local test"
    for artifact in (source, video, thumbnail):
        original = artifact.read_bytes()
        artifact.write_bytes(original + b"tampered")
        with pytest.raises(ShortsReviewError, match="hash mismatch"):
            verify()
        artifact.write_bytes(original)
    claims["nonce"] = secrets.token_hex(32)
    claims["editorial"]["composite_crop_reviewed"] = False
    sign()
    with pytest.raises(ShortsReviewError, match="crop not reviewed"):
        verify()
    claims["editorial"]["composite_crop_reviewed"] = True
    package["timeline"][0]["gameplay_rect"]["height"] = 900
    sign()
    with pytest.raises(ShortsReviewError, match="stretched or upscaled"):
        verify()

    package["timeline"][0]["gameplay_rect"]["height"] = 810
    overlays = package["timeline"][0]["text_rects"]
    package["timeline"][0]["text_rects"] = []
    sign()
    with pytest.raises(ShortsReviewError, match="requires title and branding"):
        verify()
    package["timeline"][0]["text_rects"] = overlays
    overlays[0]["y"] = 700
    sign()
    with pytest.raises(ShortsReviewError, match="text overlaps gameplay"):
        verify()
    overlays[0]["y"] = 1600
    sign()
    with pytest.raises(ShortsReviewError, match="wrong band"):
        verify()
    overlays[0]["y"] = 100
    sign()
    wrong = tmp_path / "wrong.key"
    wrong.write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes_raw())
    with pytest.raises(ShortsReviewError, match="invalid review signature"):
        verify(key_path=wrong)
    claims["issued_at"] = (now + timedelta(minutes=1)).isoformat()
    sign()
    with pytest.raises(ShortsReviewError, match="expired or invalid TTL"):
        verify()
    claims["issued_at"] = (now - timedelta(minutes=10)).isoformat()
    claims["expires_at"] = (now - timedelta(minutes=1)).isoformat()
    sign()
    with pytest.raises(ShortsReviewError, match="expired or invalid TTL"):
        verify()

    claims["issued_at"] = now.isoformat()
    claims["expires_at"] = (now + timedelta(minutes=5)).isoformat()
    claims["nonce"] = secrets.token_hex(32)
    claims["privacy"] = "public"
    sign()
    with pytest.raises(ShortsReviewError, match="privacy mismatch"):
        verify()
    claims["privacy"] = "private"
    candidates = []
    for order in ("concurrent-a", "concurrent-b"):
        claims["order_id"] = order
        sign()
        candidates.append((order, deepcopy(package)))

    def concurrent_claim(item):
        order, candidate = item
        try:
            verify_and_claim(
                candidate,
                order_id=order,
                expected_channel_id="test-channel",
                expected_session_id="test-session",
                expected_live_id="test-live",
                expected_candidate_id="test-candidate",
                expected_operations=frozenset({"publish"}),
                expected_destination="youtube_short",
                expected_privacy="private",
                expected_publish_at=None,
                public_key_path=pub,
                claims_dir=tmp_path / "claims",
            )
            return "accepted"
        except ShortsReviewError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(concurrent_claim, candidates)) == [
            "accepted",
            "review nonce already consumed",
        ]

    # Synthetic local fixture: exercises real store/ingestion, not ownership/readback.
    from src.application.services.daily_ingestion import select_recording
    from src.application.services.daily_publication import DailyPublication
    from src.application.services.daily_session_store import DailySessionStore, write_json
    from src.application.services.daily_shorts_review import (
        confirm_review,
        import_candidate,
        prepare_review,
    )

    store = DailySessionStore(tmp_path / "sessions", "test-channel")
    session_id = store.prepare_id("test-review", game="Synthetic", platform="PS5")
    state = store.load(session_id)
    state["live_id"] = "abcdefghijk"
    state["ended_at"] = now.isoformat()
    state["source"] = select_recording(
        sources=[source],
        session_dir=store.directory(session_id),
        session_id=session_id,
        live_id=state["live_id"],
    )
    assert state["source"]["sha256"] == _hash(source)
    store.record(state, "synthetic-fixture", "LIVE_FINISHED")
    manual = {k: v for k, v in package.items() if k != "review_proof"}
    manual.update(
        session_id=session_id,
        run_id=session_id,
        live_id=state["live_id"],
        local_date=state["date"],
        category_id="20",
        studio_policy="manual",
    )
    external = tmp_path / "external.json"
    write_json(external, manual)
    imported = import_candidate(store, session_id, external)
    assert imported["report"]["status"] == "REVIEW_REQUIRED"
    prepared = tmp_path / "prepared.json"
    write_json(prepared, imported)
    challenge = prepare_review(store, session_id, prepared)
    unsigned = Path(challenge.pop("package_path"))
    order_id = challenge["order_id"]
    proof = tmp_path / "proof.json"
    claim = {
        **challenge,
        "decision": "APPROVED",
        "reviewer_id": "test-only",
        "approval_message_id": "synthetic-fixture",
        "editorial": claims["editorial"],
    }
    write_json(
        proof,
        {"claims": claim, "signature": base64.b64encode(key.sign(canonical_bytes(claim))).decode()},
    )
    config = {
        "SHORTS_REVIEW_PUBLIC_KEY": str(pub),
        "SHORTS_REVIEW_AUTHORITY_ROOT": str(tmp_path / "trusted"),
        "STORAGE_PATH": str(tmp_path / "storage"),
    }
    (tmp_path / "trusted").mkdir()
    original_env = {name: os.environ.get(name) for name in config}
    try:
        os.environ.update(config)
        publication = DailyPublication(store=store)
        # Default route remains fail-closed, even exact candidate/package.
        with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
            publication.register_candidate(
                channel_id=store.channel_id,
                session_id=session_id,
                live_id=state["live_id"],
                package_path=str(unsigned),
            )
        assert confirm_review(store, session_id, order_id, proof) == order_id
        assert confirm_review(store, session_id, order_id, proof) == order_id
        record, _ = publication.ledger.load_package(order_id)
        assert record["operations"] == ["metadata", "publish", "thumbnail"]
        from dataclasses import replace

        from src.application.services.publication.publication_gateway import (
            PublicationGatewayError,
            reviewed_upload_attempt,
        )
        from src.domain.value_objects.publication_intent import PublicationIntent, idempotency_key

        intent = PublicationIntent(
            record["owner_order_hash"],
            store.channel_id,
            state["live_id"],
            imported["candidate_id"],
            "upload_private",
            (imported["video_sha256"], imported["source_sha256"]),
            metadata_payload={"file_path": imported["video_path"], "title": imported["title"]},
            privacy_status="private",
            order_id=order_id,
        )
        receipts = Path(config["STORAGE_PATH"]) / "publication" / "receipts"
        receipts.mkdir(parents=True)
        old_key = idempotency_key(replace(intent, order_id="old-review-order"))
        old_attempt = receipts / f"{old_key}.attempt.json"
        historical = {
            "idempotency_key": old_key,
            "order_id": "old-review-order",
            "channel_id": store.channel_id,
            "source_hashes": list(intent.source_hashes),
            "state": "uploaded",
            "remote_video_id": "abcdefghijk",
        }
        write_json(old_attempt, historical)
        with pytest.raises(PublicationGatewayError, match="another order or is ambiguous"):
            publication.publish_candidate(order_id=order_id, session_id=session_id)
        assert "_client" not in publication.__dict__
        old_attempt.unlink()
        stable = hashlib.sha256(
            __import__("json")
            .dumps((store.channel_id, state["live_id"], imported["candidate_id"]))
            .encode()
        ).hexdigest()
        stable_attempt = receipts / f"{stable}.attempt.json"
        historical.update(idempotency_key=stable, order_id=order_id)
        write_json(stable_attempt, historical)
        assert reviewed_upload_attempt(receipts, intent) == historical
        historical["state"] = "started"
        historical.pop("remote_video_id")
        write_json(stable_attempt, historical)
        with pytest.raises(PublicationGatewayError, match="another order or is ambiguous"):
            publication.publish_candidate(order_id=order_id, session_id=session_id)
        assert "_client" not in publication.__dict__
        stable_attempt.unlink()
        artifact = Path(imported["video_path"])
        artifact.chmod(0o644)
        artifact.write_bytes(artifact.read_bytes() + b"tampered")
        # No actual API call: rendered bytes reject before resolving credentials/client.
        with pytest.raises(ValueError, match="rendered video changed"):
            publication.publish_candidate(order_id=order_id, session_id=session_id)
        with pytest.raises(ValueError, match="cannot authorize existing video"):
            publication.publish_existing_candidate(
                order_id=order_id, session_id=session_id, video_id="abcdefghijk"
            )
    finally:
        for name, value in original_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    # Real local reservation under the same daily account/day lock. Isolated
    # store uses profile ID only; no credentials or real inventory/ownership.
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

    reserved_store = DailySessionStore(tmp_path / "capacity-sessions", BERTO_EDITORIAL_CHANNEL_ID)
    sid = reserved_store.prepare_id("capacity-test", game="Synthetic", platform="PS5")
    reserved_state = reserved_store.load(sid)
    reserved_state["live_id"] = "abcdefghijk"
    reserved_state["ended_at"] = now.isoformat()
    reserved_state["source"] = select_recording(
        sources=[source],
        session_dir=reserved_store.directory(sid),
        session_id=sid,
        live_id=reserved_state["live_id"],
    )
    reserved_store.record(reserved_state, "synthetic-fixture", "LIVE_FINISHED")
    manual.update(
        channel_id=reserved_store.channel_id,
        session_id=sid,
        run_id=sid,
        local_date=reserved_state["date"],
    )
    write_json(external, manual)
    reserved = import_candidate(reserved_store, sid, external)
    capacity = __import__("json").loads(
        (reserved_store.root / ".daily-short-capacity.json").read_text()
    )
    rows = capacity["channels"][reserved_store.channel_id]
    assert len(rows) == 1
    claim = next(iter(rows.values()))
    assert claim["video_sha256"] == reserved["video_sha256"]
    assert claim["candidate_id"] == reserved["candidate_id"]
    manual["candidate_id"] = "another-candidate"
    write_json(external, manual)
    with pytest.raises(ValueError, match="reservation unavailable"):
        import_candidate(reserved_store, sid, external)
    assert set(reserved_store.load(sid)["candidates"]) == {reserved["candidate_id"]}
