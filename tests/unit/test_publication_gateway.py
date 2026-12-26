"""T07 gate: a fake API proves idempotency, resume, collisions, channel
mismatch, processing failure and exact readback. No test here ever touches
the real YouTube API.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.application.services.publication.channel_guard import ChannelMismatchError
from src.application.services.publication.publication_gateway import (
    PublicationGateway,
    PublicationGatewayError,
    ScheduleCollisionError,
    UploadNotFoundError,
)
from src.application.services.write_barrier import MasterAuthorization, WriteBarrierViolation
from src.domain.value_objects.publication_intent import PublicationIntent
from tests.fakes.fake_youtube_api import FakeYouTubeApi

CHANNEL = "UC_test_channel"


def _auth() -> MasterAuthorization:
    return MasterAuthorization(owner_order_hash="deadbeef", granted_at=datetime.now(UTC))


def _upload_intent(**overrides) -> PublicationIntent:
    base = {
        "owner_order_hash": "deadbeef",
        "channel_id": CHANNEL,
        "source_id": "live-001",
        "candidate_id": "short-1",
        "operation": "upload_private",
        "source_hashes": ("a" * 64,),
        "metadata_payload": {"title": "Sniper na laje"},
    }
    base.update(overrides)
    return PublicationIntent(**base)


def test_upload_is_idempotent_on_repeated_apply() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    intent = _upload_intent()

    first = gateway.apply(intent, authorization=_auth())
    second = gateway.apply(intent, authorization=_auth())

    assert first == second
    assert len(api._videos) == 1, "a repeated upload intent must never create a second video"


def test_resume_after_processing_delay_eventually_succeeds() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL, processing_delay_calls=3)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL, processing_poll_limit=10)
    intent = _upload_intent()

    receipt = gateway.apply(intent, authorization=_auth())

    assert receipt.processing_status == "succeeded"
    assert receipt.readback_matches is True


def test_processing_failure_is_reported_never_hidden_as_success() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL, processing_delay_calls=1, fail_processing=True)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    intent = _upload_intent()

    receipt = gateway.apply(intent, authorization=_auth())

    assert receipt.processing_status == "failed"
    assert receipt.readback_matches is False


def test_channel_mismatch_blocks_any_mutation() -> None:
    api = FakeYouTubeApi(channel_id="UC_other_channel")
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    intent = _upload_intent()

    with pytest.raises(ChannelMismatchError):
        gateway.apply(intent, authorization=_auth())
    assert len(api._videos) == 0, "no video may be created when the channel is wrong"


def test_apply_without_master_authorization_is_rejected() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    intent = _upload_intent()

    with pytest.raises(WriteBarrierViolation):
        gateway.apply(intent, authorization=None)  # type: ignore[arg-type]


def test_update_metadata_requires_a_prior_upload() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    intent = _upload_intent(operation="update_metadata", metadata_payload={"title": "x"})

    with pytest.raises(UploadNotFoundError):
        gateway.apply(intent, authorization=_auth())


def test_update_metadata_gets_full_record_and_preserves_untouched_fields() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    gateway.apply(
        _upload_intent(metadata_payload={"title": "Original", "tags": ["arma"]}),
        authorization=_auth(),
    )

    update_receipt = gateway.apply(
        _upload_intent(operation="update_metadata", metadata_payload={"title": "Novo título"}),
        authorization=_auth(),
    )

    assert update_receipt.readback_matches is True
    video = list(api._videos.values())[0]
    assert video["metadata"]["title"] == "Novo título"
    assert video["metadata"]["tags"] == ["arma"], "fields not sent must be preserved, never dropped"


def test_set_thumbnail_readback_confirms_exact_hash(tmp_path) -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    gateway.apply(_upload_intent(), authorization=_auth())
    thumbnail = tmp_path / "thumb.jpg"
    thumbnail.write_bytes(b"reviewed thumbnail")
    import hashlib

    thumbnail_sha256 = hashlib.sha256(thumbnail.read_bytes()).hexdigest()

    receipt = gateway.apply(
        _upload_intent(
            operation="set_thumbnail",
            thumbnail_sha256=thumbnail_sha256,
            thumbnail_path=str(thumbnail),
        ),
        authorization=_auth(),
    )

    assert receipt.readback_matches is True
    assert list(api._videos.values())[0]["thumbnail_sha256"] == thumbnail_sha256


def test_schedule_publish_rejects_collision_on_the_same_channel_slot() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    gateway.apply(_upload_intent(candidate_id="short-1"), authorization=_auth())
    gateway.apply(
        _upload_intent(candidate_id="short-2", source_hashes=("c" * 64,)), authorization=_auth()
    )

    slot = "2026-11-11T12:00:00+00:00"
    gateway.apply(
        _upload_intent(
            candidate_id="short-1",
            operation="schedule_publish",
            scheduled_publish_at_utc=slot,
        ),
        authorization=_auth(),
    )

    with pytest.raises(ScheduleCollisionError):
        gateway.apply(
            _upload_intent(
                candidate_id="short-2",
                source_hashes=("c" * 64,),
                operation="schedule_publish",
                scheduled_publish_at_utc=slot,
            ),
            authorization=_auth(),
        )


def test_schedule_publish_refuses_an_already_public_video() -> None:
    api = FakeYouTubeApi(channel_id=CHANNEL)
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    gateway.apply(_upload_intent(), authorization=_auth())
    video_id = list(api._videos.keys())[0]
    api._videos[video_id]["privacy_status"] = "public"

    with pytest.raises(PublicationGatewayError):
        gateway.apply(
            _upload_intent(
                operation="schedule_publish",
                scheduled_publish_at_utc="2026-11-11T12:00:00+00:00",
            ),
            authorization=_auth(),
        )
