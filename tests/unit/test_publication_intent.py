"""
Tests for PublicationIntent and PublicationReceipt value objects.

Covers:
- Valid creation
- Field validation (required, format, non-empty)
- Timezone-aware datetime enforcement
- related_video_policy must always be "disabled"
- Idempotency key generation (deterministic, stable across metadata changes)
- YouTube video ID format validation for receipts
"""

from datetime import UTC, datetime

import pytest

from src.domain.value_objects.publication_intent import (
    InvalidPublicationIntentError,
    InvalidPublicationReceiptError,
    PublicationIntent,
    PublicationReceipt,
    idempotency_key,
)

# ============================================================================
# FIXTURES AND HELPERS
# ============================================================================


@pytest.fixture
def valid_publication_intent_kwargs():
    """Provide minimal valid kwargs for PublicationIntent."""
    return {
        "owner_order_hash": "abc123def456" * 5 + "abc123d",  # 64 chars, valid SHA256 hex
        "channel_id": "UC1234567890",
        "source_id": "live_2026_11_10_001",
        "candidate_id": "candidate_short_001",
        "operation": "upload_private",
        "source_hashes": ("hash1", "hash2"),
        "created_at": datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC),
    }


@pytest.fixture
def valid_publication_receipt_kwargs():
    """Provide minimal valid kwargs for PublicationReceipt."""
    return {
        "idempotency_key": "abc123def456" * 5 + "abc123d",  # 64 chars
        "remote_video_id": "dQw4w9WgXcQ",  # Real YouTube video ID format
        "applied_at_utc": datetime(2026, 11, 10, 12, 0, 1, tzinfo=UTC),
    }


# ============================================================================
# PublicationIntent CREATION AND VALIDATION
# ============================================================================


def test_publication_intent_valid_creation(valid_publication_intent_kwargs):
    """Test successful creation of PublicationIntent with valid inputs."""
    intent = PublicationIntent(**valid_publication_intent_kwargs)

    assert intent.owner_order_hash == valid_publication_intent_kwargs["owner_order_hash"]
    assert intent.channel_id == "UC1234567890"
    assert intent.source_id == "live_2026_11_10_001"
    assert intent.candidate_id == "candidate_short_001"
    assert intent.operation == "upload_private"
    assert intent.source_hashes == ("hash1", "hash2")
    assert intent.privacy_status == "private"
    assert intent.related_video_policy == "disabled"


def test_publication_intent_valid_with_optional_fields(valid_publication_intent_kwargs):
    """Test creation with optional fields populated."""
    valid_publication_intent_kwargs.update(
        {
            "render_sha256": "render_hash_001",
            "thumbnail_sha256": "thumb_hash_001",
            "metadata_payload": {"title": "Test Video", "description": "Test"},
            "scheduled_publish_at_utc": "2026-11-10T15:00:00+00:00",
            "privacy_status": "unlisted",
        }
    )

    intent = PublicationIntent(**valid_publication_intent_kwargs)
    assert intent.render_sha256 == "render_hash_001"
    assert intent.thumbnail_sha256 == "thumb_hash_001"
    assert intent.metadata_payload == {"title": "Test Video", "description": "Test"}
    assert intent.scheduled_publish_at_utc == "2026-11-10T15:00:00+00:00"
    assert intent.privacy_status == "unlisted"


def test_publication_intent_rejects_related_video_policy_not_disabled(
    valid_publication_intent_kwargs,
):
    """Test that related_video_policy must ALWAYS be 'disabled'."""
    valid_publication_intent_kwargs["related_video_policy"] = "enabled"

    with pytest.raises(
        InvalidPublicationIntentError, match="related_video_policy must always be 'disabled'"
    ):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_related_video_policy_other_values(
    valid_publication_intent_kwargs,
):
    """Test that related_video_policy rejects other literal values."""
    for invalid_value in ["suggested", "auto", ""]:
        valid_publication_intent_kwargs["related_video_policy"] = invalid_value
        with pytest.raises(InvalidPublicationIntentError):
            PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_empty_owner_order_hash(valid_publication_intent_kwargs):
    """Test that empty owner_order_hash is rejected."""
    valid_publication_intent_kwargs["owner_order_hash"] = ""

    with pytest.raises(InvalidPublicationIntentError, match="owner_order_hash"):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_empty_channel_id(valid_publication_intent_kwargs):
    """Test that empty channel_id is rejected."""
    valid_publication_intent_kwargs["channel_id"] = ""

    with pytest.raises(InvalidPublicationIntentError, match="channel_id"):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_empty_source_id(valid_publication_intent_kwargs):
    """Test that empty source_id is rejected."""
    valid_publication_intent_kwargs["source_id"] = ""

    with pytest.raises(InvalidPublicationIntentError, match="source_id"):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_empty_candidate_id(valid_publication_intent_kwargs):
    """Test that empty candidate_id is rejected."""
    valid_publication_intent_kwargs["candidate_id"] = ""

    with pytest.raises(InvalidPublicationIntentError, match="candidate_id"):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_empty_source_hashes(valid_publication_intent_kwargs):
    """Test that empty source_hashes tuple is rejected."""
    valid_publication_intent_kwargs["source_hashes"] = ()

    with pytest.raises(
        InvalidPublicationIntentError, match="source_hashes must be a non-empty tuple"
    ):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_naive_created_at(valid_publication_intent_kwargs):
    """Test that timezone-naive created_at is rejected."""
    valid_publication_intent_kwargs["created_at"] = datetime(2026, 11, 10, 12, 0, 0)  # No timezone

    with pytest.raises(InvalidPublicationIntentError, match="created_at must be timezone-aware"):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_rejects_naive_scheduled_publish_at_utc(valid_publication_intent_kwargs):
    """Test that scheduled_publish_at_utc without timezone is rejected."""
    valid_publication_intent_kwargs["scheduled_publish_at_utc"] = (
        "2026-11-10T15:00:00"  # No timezone
    )

    with pytest.raises(
        InvalidPublicationIntentError, match="scheduled_publish_at_utc must include timezone"
    ):
        PublicationIntent(**valid_publication_intent_kwargs)


def test_publication_intent_accepts_scheduled_publish_at_utc_with_z(
    valid_publication_intent_kwargs,
):
    """Test that scheduled_publish_at_utc with Z suffix (UTC) is accepted."""
    valid_publication_intent_kwargs["scheduled_publish_at_utc"] = "2026-11-10T15:00:00Z"

    intent = PublicationIntent(**valid_publication_intent_kwargs)
    assert intent.scheduled_publish_at_utc == "2026-11-10T15:00:00Z"


def test_publication_intent_accepts_scheduled_publish_at_utc_with_offset(
    valid_publication_intent_kwargs,
):
    """Test that scheduled_publish_at_utc with +00:00 offset is accepted."""
    valid_publication_intent_kwargs["scheduled_publish_at_utc"] = "2026-11-10T15:00:00+00:00"

    intent = PublicationIntent(**valid_publication_intent_kwargs)
    assert intent.scheduled_publish_at_utc == "2026-11-10T15:00:00+00:00"


# ============================================================================
# IDEMPOTENCY KEY TESTS
# ============================================================================


def test_idempotency_key_deterministic(valid_publication_intent_kwargs):
    """Test that idempotency_key produces the same result for the same intent."""
    intent1 = PublicationIntent(**valid_publication_intent_kwargs)
    intent2 = PublicationIntent(**valid_publication_intent_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 == key2
    assert len(key1) == 64  # SHA256 hex is 64 characters


def test_idempotency_key_stable_across_metadata_changes(valid_publication_intent_kwargs):
    """Test that idempotency_key is STABLE when metadata_payload changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["metadata_payload"] = {"title": "Video A"}

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["metadata_payload"] = {"title": "Video B", "description": "Different"}

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    # Keys MUST be identical because the 4 key fields (channel, source, candidate, operation) are the same
    assert key1 == key2, "Idempotency key must not change when metadata_payload changes"


def test_idempotency_key_stable_across_created_at_changes(valid_publication_intent_kwargs):
    """Test that idempotency_key is STABLE when created_at changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["created_at"] = datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC)

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["created_at"] = datetime(2026, 11, 10, 13, 0, 0, tzinfo=UTC)

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 == key2, "Idempotency key must not change when created_at changes"


def test_idempotency_key_stable_across_hash_changes(valid_publication_intent_kwargs):
    """Test that idempotency_key is STABLE when hashes change."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["render_sha256"] = "hash_render_001"
    intent1_kwargs["thumbnail_sha256"] = "hash_thumb_001"
    intent1_kwargs["source_hashes"] = ("hash1",)

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["render_sha256"] = "hash_render_002"
    intent2_kwargs["thumbnail_sha256"] = "hash_thumb_002"
    intent2_kwargs["source_hashes"] = ("hash1", "hash2", "hash3")

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 == key2, "Idempotency key must not change when hashes change"


def test_idempotency_key_changes_with_channel_id(valid_publication_intent_kwargs):
    """Test that idempotency_key CHANGES when channel_id changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["channel_id"] = "UC0000000000"

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["channel_id"] = "UC1111111111"

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 != key2, "Idempotency key MUST change when channel_id changes"


def test_idempotency_key_changes_with_source_id(valid_publication_intent_kwargs):
    """Test that idempotency_key CHANGES when source_id changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["source_id"] = "live_2026_11_10_001"

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["source_id"] = "live_2026_11_10_002"

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 != key2, "Idempotency key MUST change when source_id changes"


def test_idempotency_key_changes_with_candidate_id(valid_publication_intent_kwargs):
    """Test that idempotency_key CHANGES when candidate_id changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["candidate_id"] = "candidate_short_001"

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["candidate_id"] = "candidate_short_002"

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 != key2, "Idempotency key MUST change when candidate_id changes"


def test_idempotency_key_changes_with_operation(valid_publication_intent_kwargs):
    """Test that idempotency_key CHANGES when operation changes."""
    intent1_kwargs = valid_publication_intent_kwargs.copy()
    intent1_kwargs["operation"] = "upload_private"

    intent2_kwargs = valid_publication_intent_kwargs.copy()
    intent2_kwargs["operation"] = "update_metadata"

    intent1 = PublicationIntent(**intent1_kwargs)
    intent2 = PublicationIntent(**intent2_kwargs)

    key1 = idempotency_key(intent1)
    key2 = idempotency_key(intent2)

    assert key1 != key2, "Idempotency key MUST change when operation changes"


# ============================================================================
# PublicationReceipt CREATION AND VALIDATION
# ============================================================================


def test_publication_receipt_valid_creation(valid_publication_receipt_kwargs):
    """Test successful creation of PublicationReceipt with valid inputs."""
    receipt = PublicationReceipt(**valid_publication_receipt_kwargs)

    assert receipt.idempotency_key == valid_publication_receipt_kwargs["idempotency_key"]
    assert receipt.remote_video_id == "dQw4w9WgXcQ"
    assert receipt.processing_status == "pending"
    assert receipt.readback_matches is False


def test_publication_receipt_valid_with_all_fields(valid_publication_receipt_kwargs):
    """Test creation with all fields populated."""
    valid_publication_receipt_kwargs.update(
        {
            "sent_hashes": ("hash1", "hash2"),
            "processing_status": "succeeded",
            "readback_matches": True,
        }
    )

    receipt = PublicationReceipt(**valid_publication_receipt_kwargs)
    assert receipt.sent_hashes == ("hash1", "hash2")
    assert receipt.processing_status == "succeeded"
    assert receipt.readback_matches is True


def test_publication_receipt_rejects_empty_idempotency_key(valid_publication_receipt_kwargs):
    """Test that empty idempotency_key is rejected."""
    valid_publication_receipt_kwargs["idempotency_key"] = ""

    with pytest.raises(InvalidPublicationReceiptError, match="idempotency_key"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_rejects_empty_remote_video_id(valid_publication_receipt_kwargs):
    """Test that empty remote_video_id is rejected."""
    valid_publication_receipt_kwargs["remote_video_id"] = ""

    with pytest.raises(InvalidPublicationReceiptError, match="remote_video_id"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_rejects_invalid_video_id_too_short(valid_publication_receipt_kwargs):
    """Test that YouTube video ID with wrong length is rejected."""
    valid_publication_receipt_kwargs["remote_video_id"] = "dQw4w9WgXc"  # 10 chars, not 11

    with pytest.raises(InvalidPublicationReceiptError, match="11 alphanumeric characters"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_rejects_invalid_video_id_too_long(valid_publication_receipt_kwargs):
    """Test that YouTube video ID with wrong length is rejected."""
    valid_publication_receipt_kwargs["remote_video_id"] = "dQw4w9WgXcQX"  # 12 chars, not 11

    with pytest.raises(InvalidPublicationReceiptError, match="11 alphanumeric characters"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_rejects_invalid_video_id_wrong_chars(valid_publication_receipt_kwargs):
    """Test that YouTube video ID with invalid characters is rejected."""
    valid_publication_receipt_kwargs["remote_video_id"] = "dQw4w9WgXc!"  # Invalid char "!"

    with pytest.raises(InvalidPublicationReceiptError, match="11 alphanumeric characters"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_accepts_various_valid_video_ids(valid_publication_receipt_kwargs):
    """Test that various valid YouTube video ID formats are accepted."""
    valid_ids = [
        "dQw4w9WgXcQ",  # Original
        "ABCDEFGHIJK",  # All uppercase
        "abcdefghijk",  # All lowercase
        "a-b_c-d_e-f",  # With hyphens and underscores
        "123456789AB",  # Mixed alphanumeric
    ]

    for valid_id in valid_ids:
        valid_publication_receipt_kwargs["remote_video_id"] = valid_id
        receipt = PublicationReceipt(**valid_publication_receipt_kwargs)
        assert receipt.remote_video_id == valid_id


def test_publication_receipt_rejects_naive_applied_at_utc(valid_publication_receipt_kwargs):
    """Test that timezone-naive applied_at_utc is rejected."""
    valid_publication_receipt_kwargs["applied_at_utc"] = datetime(
        2026, 11, 10, 12, 0, 0
    )  # No timezone

    with pytest.raises(
        InvalidPublicationReceiptError, match="applied_at_utc must be timezone-aware"
    ):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_rejects_invalid_processing_status(valid_publication_receipt_kwargs):
    """Test that invalid processing_status is rejected."""
    valid_publication_receipt_kwargs["processing_status"] = "in_progress"

    with pytest.raises(InvalidPublicationReceiptError, match="processing_status"):
        PublicationReceipt(**valid_publication_receipt_kwargs)


def test_publication_receipt_accepts_all_processing_statuses(valid_publication_receipt_kwargs):
    """Test that all valid processing statuses are accepted."""
    for status in ["pending", "succeeded", "failed"]:
        valid_publication_receipt_kwargs["processing_status"] = status
        receipt = PublicationReceipt(**valid_publication_receipt_kwargs)
        assert receipt.processing_status == status


# ============================================================================
# FROZEN DATACLASS TESTS (IMMUTABILITY)
# ============================================================================


def test_publication_intent_is_frozen(valid_publication_intent_kwargs):
    """Test that PublicationIntent is immutable."""
    intent = PublicationIntent(**valid_publication_intent_kwargs)

    with pytest.raises((AttributeError, Exception)):  # frozen dataclass raises FrozenInstanceError
        intent.operation = "update_metadata"


def test_publication_receipt_is_frozen(valid_publication_receipt_kwargs):
    """Test that PublicationReceipt is immutable."""
    receipt = PublicationReceipt(**valid_publication_receipt_kwargs)

    with pytest.raises((AttributeError, Exception)):  # frozen dataclass raises FrozenInstanceError
        receipt.processing_status = "succeeded"


# ============================================================================
# INTEGRATION: INTENT -> KEY -> RECEIPT WORKFLOW
# ============================================================================


def test_intent_key_receipt_workflow(
    valid_publication_intent_kwargs, valid_publication_receipt_kwargs
):
    """Test a realistic workflow: create intent, derive key, create receipt with key."""
    # Create an intent
    intent = PublicationIntent(**valid_publication_intent_kwargs)

    # Derive the idempotency key
    key = idempotency_key(intent)

    # Create a receipt with that key
    valid_publication_receipt_kwargs["idempotency_key"] = key
    receipt = PublicationReceipt(**valid_publication_receipt_kwargs)

    # Verify the workflow
    assert receipt.idempotency_key == key
    assert len(key) == 64
    assert isinstance(receipt.remote_video_id, str)
