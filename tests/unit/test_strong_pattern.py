"""
Test suite for StrongPattern value object (T04 - memory and learning).
"""

import pytest
from datetime import datetime, timezone, timedelta

from src.domain.value_objects.strong_pattern import (
    StrongPattern,
    PatternState,
    InvalidStrongPatternError,
    PatternPromotionError,
    promote_to_validated,
    demote_or_invalidate,
)


@pytest.fixture
def sample_strong_pattern() -> StrongPattern:
    """Create a valid StrongPattern for testing."""
    return StrongPattern(
        version=1,
        scope="tags",
        signal_observed="PVP tag boosts CTR by 15%",
        direction="positive",
        effect_size=0.15,
        confidence_class="medium",
        evidence_ids=("video_001", "video_002", "analytics_003"),
        valid_from=datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc),
        valid_until=datetime(2027, 11, 1, 10, 0, 0, tzinfo=timezone.utc),
        state="CANDIDATE",
    )


class TestStrongPatternCreation:
    """Tests for valid StrongPattern creation."""

    def test_create_valid_pattern(self, sample_strong_pattern):
        """Valid pattern should be created without error."""
        assert sample_strong_pattern.version == 1
        assert sample_strong_pattern.scope == "tags"
        assert sample_strong_pattern.state == "CANDIDATE"
        assert len(sample_strong_pattern.evidence_ids) == 3

    def test_pattern_is_frozen(self, sample_strong_pattern):
        """Pattern should be immutable (frozen dataclass)."""
        with pytest.raises(AttributeError):
            sample_strong_pattern.state = "VALIDATED"

    def test_create_pattern_without_valid_until(self):
        """Pattern can be created without valid_until (None is OK)."""
        pattern = StrongPattern(
            version=1,
            scope="keywords",
            signal_observed="Long-tail keywords increase dwell time",
            direction="positive",
            effect_size=0.08,
            confidence_class="low",
            evidence_ids=("study_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
        )
        assert pattern.valid_until is None


class TestStrongPatternValidation:
    """Tests for StrongPattern constraint validation."""

    def test_reject_version_less_than_1(self):
        """Version must be >= 1."""
        with pytest.raises(InvalidStrongPatternError, match="version must be >= 1"):
            StrongPattern(
                version=0,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
                valid_until=None,
            )

    def test_reject_empty_evidence_ids(self):
        """evidence_ids must not be empty."""
        with pytest.raises(InvalidStrongPatternError, match="evidence_ids must not be empty"):
            StrongPattern(
                version=1,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=(),
                valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
                valid_until=None,
            )

    def test_reject_naive_valid_from(self):
        """valid_from must be timezone-aware."""
        naive_dt = datetime(2026, 11, 1, 10, 0, 0)
        with pytest.raises(InvalidStrongPatternError, match="valid_from must be timezone-aware"):
            StrongPattern(
                version=1,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=naive_dt,
                valid_until=None,
            )

    def test_reject_naive_valid_until(self):
        """valid_until must be timezone-aware if provided."""
        aware_from = datetime(2026, 11, 1, tzinfo=timezone.utc)
        naive_until = datetime(2027, 11, 1)
        with pytest.raises(InvalidStrongPatternError, match="valid_until must be timezone-aware"):
            StrongPattern(
                version=1,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=aware_from,
                valid_until=naive_until,
            )

    def test_reject_valid_until_equal_to_valid_from(self):
        """valid_until must be strictly > valid_from."""
        dt = datetime(2026, 11, 1, tzinfo=timezone.utc)
        with pytest.raises(InvalidStrongPatternError, match="valid_until.*must be >"):
            StrongPattern(
                version=1,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=dt,
                valid_until=dt,
            )

    def test_reject_valid_until_before_valid_from(self):
        """valid_until must be after valid_from."""
        from_dt = datetime(2026, 11, 2, tzinfo=timezone.utc)
        until_dt = datetime(2026, 11, 1, tzinfo=timezone.utc)
        with pytest.raises(InvalidStrongPatternError, match="valid_until.*must be >"):
            StrongPattern(
                version=1,
                scope="tags",
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=from_dt,
                valid_until=until_dt,
            )


class TestPromoteToValidated:
    """Tests for promote_to_validated function."""

    def test_promote_with_external_repetition(self, sample_strong_pattern):
        """Pattern promotes to VALIDATED with external_repetition_count >= 1."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=1,
            own_publication_count=0,
        )
        assert promoted.state == "VALIDATED"
        assert promoted.version == sample_strong_pattern.version
        assert promoted.scope == sample_strong_pattern.scope

    def test_promote_with_own_publications(self, sample_strong_pattern):
        """Pattern promotes to VALIDATED with own_publication_count >= 3."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=0,
            own_publication_count=3,
        )
        assert promoted.state == "VALIDATED"

    def test_promote_with_both_criteria_met(self, sample_strong_pattern):
        """Pattern promotes when both criteria are met."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=2,
            own_publication_count=5,
        )
        assert promoted.state == "VALIDATED"

    def test_reject_promotion_without_criteria(self, sample_strong_pattern):
        """Promotion fails without meeting criteria."""
        with pytest.raises(PatternPromotionError, match="Promotion requires"):
            promote_to_validated(
                sample_strong_pattern,
                external_repetition_count=0,
                own_publication_count=2,
            )

    def test_reject_promotion_from_non_candidate(self):
        """Can only promote from CANDIDATE state."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="VALIDATED",  # Already validated
        )
        with pytest.raises(PatternPromotionError, match="Can only promote from CANDIDATE"):
            promote_to_validated(
                pattern,
                external_repetition_count=1,
                own_publication_count=0,
            )

    def test_promote_returns_new_instance(self, sample_strong_pattern):
        """promote_to_validated returns a new instance (not same object)."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=1,
            own_publication_count=0,
        )
        assert promoted is not sample_strong_pattern
        assert sample_strong_pattern.state == "CANDIDATE"  # Original unchanged
        assert promoted.state == "VALIDATED"


class TestDemoteOrInvalidate:
    """Tests for demote_or_invalidate function."""

    def test_no_change_when_not_contradicted(self, sample_strong_pattern):
        """Pattern unchanged when contradicted=False."""
        result = demote_or_invalidate(sample_strong_pattern, contradicted=False)
        assert result is sample_strong_pattern

    def test_validated_becomes_demoted(self):
        """VALIDATED pattern becomes DEMOTED when contradicted."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="VALIDATED",
        )
        result = demote_or_invalidate(pattern, contradicted=True)
        assert result.state == "DEMOTED"

    def test_candidate_becomes_invalidated(self, sample_strong_pattern):
        """CANDIDATE pattern becomes INVALIDATED when contradicted."""
        assert sample_strong_pattern.state == "CANDIDATE"
        result = demote_or_invalidate(sample_strong_pattern, contradicted=True)
        assert result.state == "INVALIDATED"

    def test_demoted_becomes_invalidated(self):
        """DEMOTED pattern becomes INVALIDATED when contradicted."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="DEMOTED",
        )
        result = demote_or_invalidate(pattern, contradicted=True)
        assert result.state == "INVALIDATED"

    def test_invalidated_stays_invalidated(self):
        """INVALIDATED pattern stays INVALIDATED when contradicted again."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="INVALIDATED",
        )
        result = demote_or_invalidate(pattern, contradicted=True)
        assert result.state == "INVALIDATED"
        assert result is not pattern  # But new instance

    def test_demote_returns_new_instance(self):
        """demote_or_invalidate returns new instance."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="VALIDATED",
        )
        result = demote_or_invalidate(pattern, contradicted=True)
        assert result is not pattern
        assert pattern.state == "VALIDATED"  # Original unchanged


class TestPatternStateTransitions:
    """Tests for valid state transitions."""

    def test_candidate_to_validated_path(self, sample_strong_pattern):
        """CANDIDATE → VALIDATED is valid."""
        assert sample_strong_pattern.state == "CANDIDATE"
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=1,
            own_publication_count=0,
        )
        assert promoted.state == "VALIDATED"

    def test_validated_to_demoted_path(self):
        """VALIDATED → DEMOTED is valid."""
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="test",
            direction="positive",
            effect_size=0.1,
            confidence_class="medium",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
            state="VALIDATED",
        )
        demoted = demote_or_invalidate(pattern, contradicted=True)
        assert demoted.state == "DEMOTED"

    def test_candidate_to_invalidated_path(self, sample_strong_pattern):
        """CANDIDATE → INVALIDATED is valid."""
        assert sample_strong_pattern.state == "CANDIDATE"
        invalidated = demote_or_invalidate(sample_strong_pattern, contradicted=True)
        assert invalidated.state == "INVALIDATED"


class TestEdgeCases:
    """Tests for edge cases and boundary conditions."""

    def test_pattern_with_single_evidence(self):
        """Pattern with single evidence ID is valid."""
        pattern = StrongPattern(
            version=1,
            scope="visual",
            signal_observed="Brush font increases engagement",
            direction="positive",
            effect_size=0.20,
            confidence_class="high",
            evidence_ids=("thumb_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
        )
        assert len(pattern.evidence_ids) == 1

    def test_pattern_with_many_evidence(self):
        """Pattern with many evidence IDs is valid."""
        evidence = tuple(f"ev_{i:04d}" for i in range(100))
        pattern = StrongPattern(
            version=1,
            scope="tags",
            signal_observed="Heavily researched pattern",
            direction="positive",
            effect_size=0.05,
            confidence_class="high",
            evidence_ids=evidence,
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
        )
        assert len(pattern.evidence_ids) == 100

    def test_promote_at_exact_boundary_external_1(self, sample_strong_pattern):
        """Promotion at exact boundary: external_repetition_count = 1."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=1,
            own_publication_count=0,
        )
        assert promoted.state == "VALIDATED"

    def test_promote_at_exact_boundary_own_3(self, sample_strong_pattern):
        """Promotion at exact boundary: own_publication_count = 3."""
        promoted = promote_to_validated(
            sample_strong_pattern,
            external_repetition_count=0,
            own_publication_count=3,
        )
        assert promoted.state == "VALIDATED"

    def test_reject_promotion_just_below_boundaries(self, sample_strong_pattern):
        """Promotion rejected just below both boundaries."""
        with pytest.raises(PatternPromotionError):
            promote_to_validated(
                sample_strong_pattern,
                external_repetition_count=0,
                own_publication_count=2,
            )

    def test_effect_size_negative_allowed(self):
        """Negative effect_size is allowed (for negative direction)."""
        pattern = StrongPattern(
            version=1,
            scope="hooks",
            signal_observed="Clickbait reduces retention",
            direction="negative",
            effect_size=-0.25,
            confidence_class="high",
            evidence_ids=("ev_001",),
            valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
            valid_until=None,
        )
        assert pattern.effect_size == -0.25

    def test_various_scopes(self):
        """All allowed scopes are valid."""
        scopes = ["tags", "keywords", "hooks", "retention", "ctr", "avd_avp",
                  "engagement_per_mille", "schedule", "visual"]
        for scope in scopes:
            pattern = StrongPattern(
                version=1,
                scope=scope,
                signal_observed="test",
                direction="positive",
                effect_size=0.1,
                confidence_class="medium",
                evidence_ids=("ev_001",),
                valid_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
                valid_until=None,
            )
            assert pattern.scope == scope
