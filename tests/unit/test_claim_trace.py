"""Tests for claim trace validator."""

from datetime import datetime, timezone
import pytest

from src.application.services.research.claim_trace import (
    EvidenceRef,
    MetadataClaim,
    UnsupportedClaimError,
    validate_claim,
    validate_claims_batch,
)


class TestEvidenceRef:
    """Tests for EvidenceRef dataclass."""

    def test_valid_evidence_ref(self) -> None:
        """Test creation of valid EvidenceRef with timezone-aware datetime."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        assert ref.kind == "video_frame"
        assert ref.ref_id == "frame_123"
        assert ref.observed_at.tzinfo is not None

    def test_evidence_ref_with_empty_ref_id_raises(self) -> None:
        """Test that EvidenceRef rejects empty ref_id."""
        with pytest.raises(ValueError, match="ref_id must not be empty"):
            EvidenceRef(
                kind="transcript",
                ref_id="",
                observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
            )

    def test_evidence_ref_with_naive_datetime_raises(self) -> None:
        """Test that EvidenceRef rejects naive (non-timezone-aware) datetime."""
        with pytest.raises(ValueError, match="timezone-aware"):
            EvidenceRef(
                kind="analytics",
                ref_id="analytics_001",
                observed_at=datetime(2026, 11, 10, 12, 30),  # No tzinfo
            )


class TestMetadataClaim:
    """Tests for MetadataClaim dataclass."""

    def test_valid_metadata_claim(self) -> None:
        """Test creation of valid MetadataClaim."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        claim = MetadataClaim(
            field_name="title",
            claim_text="This is a title",
            evidence_refs=(ref,),
        )
        assert claim.field_name == "title"
        assert claim.claim_text == "This is a title"
        assert len(claim.evidence_refs) == 1

    def test_metadata_claim_with_empty_text_raises(self) -> None:
        """Test that MetadataClaim rejects empty claim_text."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        with pytest.raises(ValueError, match="claim_text must not be empty"):
            MetadataClaim(
                field_name="title",
                claim_text="",  # Empty
                evidence_refs=(ref,),
            )


class TestValidateClaim:
    """Tests for validate_claim function."""

    def test_valid_claim_with_one_evidence_passes(self) -> None:
        """Test that a valid claim with one evidence reference passes."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        claim = MetadataClaim(
            field_name="title",
            claim_text="Amazing gameplay",
            evidence_refs=(ref,),
        )
        result = validate_claim(claim)
        assert result is claim  # Returns the same object unchanged

    def test_valid_claim_with_multiple_evidences_passes(self) -> None:
        """Test that a valid claim with multiple evidence references passes."""
        ref1 = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        ref2 = EvidenceRef(
            kind="transcript",
            ref_id="transcript_001",
            observed_at=datetime(2026, 11, 10, 12, 35, tzinfo=timezone.utc),
        )
        claim = MetadataClaim(
            field_name="description",
            claim_text="Epic match highlights",
            evidence_refs=(ref1, ref2),
        )
        result = validate_claim(claim)
        assert result is claim

    def test_claim_without_evidence_raises(self) -> None:
        """Test that a claim with no evidence references raises UnsupportedClaimError."""
        claim = MetadataClaim(
            field_name="title",
            claim_text="Unsupported claim",
            evidence_refs=(),  # Empty tuple
        )
        with pytest.raises(
            UnsupportedClaimError,
            match="has no evidence references"
        ):
            validate_claim(claim)


class TestValidateClaimsBatch:
    """Tests for validate_claims_batch function."""

    def test_batch_all_valid_returns_complete_list(self) -> None:
        """Test that a batch with all valid claims returns the complete list."""
        ref1 = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )
        ref2 = EvidenceRef(
            kind="analytics",
            ref_id="analytics_001",
            observed_at=datetime(2026, 11, 10, 12, 35, tzinfo=timezone.utc),
        )

        claim1 = MetadataClaim(
            field_name="title",
            claim_text="Great title",
            evidence_refs=(ref1,),
        )
        claim2 = MetadataClaim(
            field_name="description",
            claim_text="Great description",
            evidence_refs=(ref2,),
        )

        result = validate_claims_batch([claim1, claim2])
        assert len(result) == 2
        assert result[0] is claim1
        assert result[1] is claim2

    def test_batch_with_one_invalid_claim_raises(self) -> None:
        """Test that a batch with one invalid claim raises UnsupportedClaimError."""
        ref1 = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )

        valid_claim = MetadataClaim(
            field_name="title",
            claim_text="Valid title",
            evidence_refs=(ref1,),
        )
        invalid_claim = MetadataClaim(
            field_name="description",
            claim_text="Invalid description",
            evidence_refs=(),  # No evidence
        )

        with pytest.raises(
            UnsupportedClaimError,
            match="description"  # Must mention the field name
        ):
            validate_claims_batch([valid_claim, invalid_claim])

    def test_batch_with_invalid_in_middle_raises_and_mentions_field(self) -> None:
        """Test that invalid claim in middle of batch is caught and field name is in error."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )

        claim1 = MetadataClaim(
            field_name="title",
            claim_text="Valid title",
            evidence_refs=(ref,),
        )
        claim2 = MetadataClaim(
            field_name="thumbnail_prompt",
            claim_text="Invalid prompt",
            evidence_refs=(),  # No evidence
        )
        claim3 = MetadataClaim(
            field_name="tags",
            claim_text="Valid tags",
            evidence_refs=(ref,),
        )

        with pytest.raises(
            UnsupportedClaimError,
            match="thumbnail_prompt"  # Must mention the field name
        ):
            validate_claims_batch([claim1, claim2, claim3])

    def test_batch_with_multiple_invalid_claims_raises_all_fields(self) -> None:
        """Test that multiple invalid claims have all field names in error message."""
        ref = EvidenceRef(
            kind="video_frame",
            ref_id="frame_123",
            observed_at=datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc),
        )

        valid_claim = MetadataClaim(
            field_name="title",
            claim_text="Valid title",
            evidence_refs=(ref,),
        )
        invalid1 = MetadataClaim(
            field_name="description",
            claim_text="Invalid description",
            evidence_refs=(),
        )
        invalid2 = MetadataClaim(
            field_name="thumbnail_prompt",
            claim_text="Invalid prompt",
            evidence_refs=(),
        )

        with pytest.raises(UnsupportedClaimError) as exc_info:
            validate_claims_batch([valid_claim, invalid1, invalid2])

        error_msg = str(exc_info.value)
        assert "description" in error_msg
        assert "thumbnail_prompt" in error_msg

    def test_batch_empty_list_returns_empty_list(self) -> None:
        """Test that an empty batch returns an empty list."""
        result = validate_claims_batch([])
        assert result == []
