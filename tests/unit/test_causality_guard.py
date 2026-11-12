"""Tests for the causality_guard module enforcing causal claim requirements."""

from __future__ import annotations

import pytest

from src.application.services.learning.causality_guard import (
    AssociationClaim,
    UnsupportedCausalClaimError,
    downgrade_to_correlation,
    enforce_correlation_only,
)


class TestAssociationClaim:
    """Tests for AssociationClaim dataclass."""

    def test_valid_correlation_claim_minimal(self) -> None:
        """A correlation claim with only description is valid."""
        claim = AssociationClaim(
            description="Views correlated with upload time",
            claim_type="correlation",
        )
        assert claim.description == "Views correlated with upload time"
        assert claim.claim_type == "correlation"
        assert claim.experiment_id is None
        assert claim.experiment_kind == "none"

    def test_valid_causal_claim_minimal(self) -> None:
        """A causal claim structure can be created (validation happens in enforce_correlation_only)."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
        )
        assert claim.claim_type == "causal"

    def test_frozen_dataclass(self) -> None:
        """AssociationClaim is frozen and cannot be mutated."""
        claim = AssociationClaim(
            description="Test claim",
            claim_type="correlation",
        )
        with pytest.raises(AttributeError):
            claim.description = "Modified"  # type: ignore

    def test_empty_description_raises(self) -> None:
        """Empty or whitespace-only description raises ValueError."""
        with pytest.raises(ValueError, match="description must be non-empty"):
            AssociationClaim(
                description="",
                claim_type="correlation",
            )

        with pytest.raises(ValueError, match="description must be non-empty"):
            AssociationClaim(
                description="   ",
                claim_type="correlation",
            )


class TestEnforceCorrelationOnly:
    """Tests for enforce_correlation_only function."""

    def test_correlation_always_passes(self) -> None:
        """Correlation claims always pass regardless of experiment."""
        claim = AssociationClaim(
            description="Views correlated with upload time",
            claim_type="correlation",
        )
        result = enforce_correlation_only(claim)
        assert result == claim

    def test_correlation_with_experiment_passes(self) -> None:
        """Correlation claims pass even when backed by an experiment."""
        claim = AssociationClaim(
            description="Views correlated with upload time",
            claim_type="correlation",
            experiment_id="exp_123",
            experiment_kind="ab_test",
        )
        result = enforce_correlation_only(claim)
        assert result == claim

    def test_causal_without_experiment_id_raises(self) -> None:
        """Causal claim without experiment_id raises UnsupportedCausalClaimError."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id=None,
        )
        with pytest.raises(UnsupportedCausalClaimError):
            enforce_correlation_only(claim)

    def test_causal_with_empty_experiment_id_raises(self) -> None:
        """Causal claim with empty experiment_id raises UnsupportedCausalClaimError."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id="",
        )
        with pytest.raises(UnsupportedCausalClaimError):
            enforce_correlation_only(claim)

    def test_causal_with_experiment_kind_none_raises(self) -> None:
        """Causal claim with experiment_kind='none' raises even with experiment_id."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id="exp_123",
            experiment_kind="none",
        )
        with pytest.raises(UnsupportedCausalClaimError):
            enforce_correlation_only(claim)

    def test_causal_with_ab_test_passes(self) -> None:
        """Causal claim with valid experiment_id and experiment_kind='ab_test' passes."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id="exp_123",
            experiment_kind="ab_test",
        )
        result = enforce_correlation_only(claim)
        assert result == claim
        assert result.claim_type == "causal"

    def test_causal_with_holdout_passes(self) -> None:
        """Causal claim with valid experiment_id and experiment_kind='holdout' passes."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id="exp_456",
            experiment_kind="holdout",
        )
        result = enforce_correlation_only(claim)
        assert result == claim
        assert result.claim_type == "causal"


class TestDowngradeToCorrelation:
    """Tests for downgrade_to_correlation function."""

    def test_downgrade_correlation_claim(self) -> None:
        """Downgrading a correlation claim returns it unchanged (still correlation)."""
        claim = AssociationClaim(
            description="Views correlated with upload time",
            claim_type="correlation",
            experiment_id="exp_123",
        )
        result = downgrade_to_correlation(claim)
        assert result.claim_type == "correlation"
        assert result.description == claim.description
        assert result.experiment_id == claim.experiment_id

    def test_downgrade_causal_claim(self) -> None:
        """Downgrading a causal claim converts it to correlation."""
        claim = AssociationClaim(
            description="Title change caused higher CTR",
            claim_type="causal",
            experiment_id="exp_123",
            experiment_kind="ab_test",
        )
        result = downgrade_to_correlation(claim)
        assert result.claim_type == "correlation"
        assert result.description == "Title change caused higher CTR"
        assert result.experiment_id == "exp_123"
        assert result.experiment_kind == "ab_test"

    def test_downgrade_preserves_fields(self) -> None:
        """Downgrade preserves description, experiment_id, and experiment_kind."""
        original = AssociationClaim(
            description="A precise observation",
            claim_type="causal",
            experiment_id="exp_999",
            experiment_kind="holdout",
        )
        downgraded = downgrade_to_correlation(original)
        assert downgraded.description == original.description
        assert downgraded.experiment_id == original.experiment_id
        assert downgraded.experiment_kind == original.experiment_kind
        assert downgraded.claim_type == "correlation"
        assert original.claim_type == "causal"  # Original unchanged

    def test_downgrade_is_new_instance(self) -> None:
        """Downgrade returns a new instance, not the same object."""
        claim = AssociationClaim(
            description="Test",
            claim_type="causal",
        )
        result = downgrade_to_correlation(claim)
        assert result is not claim


class TestIntegration:
    """Integration tests combining multiple guards."""

    def test_workflow_causal_without_experiment_then_downgrade(self) -> None:
        """A causal claim without experiment can be safely downgraded."""
        claim = AssociationClaim(
            description="Possible effect of thumbnail on engagement",
            claim_type="causal",
        )

        # Would fail if enforced directly
        with pytest.raises(UnsupportedCausalClaimError):
            enforce_correlation_only(claim)

        # But can be downgraded to correlation safely
        downgraded = downgrade_to_correlation(claim)
        result = enforce_correlation_only(downgraded)
        assert result.claim_type == "correlation"

    def test_workflow_causal_with_valid_experiment(self) -> None:
        """A causal claim with valid experiment passes enforcement."""
        claim = AssociationClaim(
            description="Thumbnail style caused 15% CTR increase",
            claim_type="causal",
            experiment_id="exp_thumbnail_2026",
            experiment_kind="ab_test",
        )
        result = enforce_correlation_only(claim)
        assert result == claim
