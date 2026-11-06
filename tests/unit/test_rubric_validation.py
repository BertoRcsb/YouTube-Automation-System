"""Tests for rubric_validation module."""

import pytest

from src.application.services.rubric_validation import (
    JudgeScore,
    ValidatedJudgement,
    validate_judgement,
)


class TestJudgeScore:
    """Test JudgeScore dataclass."""

    def test_judge_score_creation(self):
        score = JudgeScore(
            dimension="clarity",
            value=4,
            cites_frame_sha256="abc123",
            observed="Text is clear",
        )
        assert score.dimension == "clarity"
        assert score.value == 4
        assert score.cites_frame_sha256 == "abc123"
        assert score.observed == "Text is clear"

    def test_judge_score_frozen(self):
        score = JudgeScore(
            dimension="clarity",
            value=4,
            cites_frame_sha256="abc123",
            observed="Text is clear",
        )
        with pytest.raises(AttributeError):
            score.value = 5


class TestValidatedJudgement:
    """Test ValidatedJudgement dataclass."""

    def test_validated_judgement_creation(self):
        scores = {
            "clarity": JudgeScore(
                dimension="clarity",
                value=4,
                cites_frame_sha256="hash1",
                observed="Observed clarity",
            )
        }
        discarded = {"hook_strength": "value out of range"}
        judgement = ValidatedJudgement(
            scores=scores,
            discarded=discarded,
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert len(judgement.scores) == 1
        assert len(judgement.discarded) == 1
        assert judgement.provider == "claude"


class TestValidateJudgement:
    """Test validate_judgement function."""

    def test_valid_single_dimension(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "Text is clear and readable",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1", "hash2"},
            factual_summary="The scene shows action",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert len(result.scores) == 1
        assert "clarity" in result.scores
        assert result.scores["clarity"].value == 4
        assert len(result.discarded) == 0

    def test_value_out_of_range_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 6,  # Out of range
                    "cites_frame_sha256": "hash1",
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual description",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_value_negative_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": -1,
                    "cites_frame_sha256": "hash1",
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_value_not_integer_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4.5,  # Float, not int
                    "cites_frame_sha256": "hash1",
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_value_boolean_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": True,  # Boolean, not int
                    "cites_frame_sha256": "hash1",
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_frame_hash_not_verified_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "unverified_hash",  # Not in verified set
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1", "hash2"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_frame_hash_missing_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    # missing cites_frame_sha256
                    "observed": "Observed text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_observed_empty_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "",  # Empty
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_observed_whitespace_only_discarded(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "   ",  # Whitespace only
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_observed_same_as_factual_summary_discarded(self):
        """Observed identical to factual_summary (anti-parroting check)."""
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "The action is clear",  # Same as factual_summary
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="The action is clear",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_observed_case_insensitive_parroting_check(self):
        """Case-insensitive comparison for parroting detection."""
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "THE ACTION IS CLEAR",  # Different case
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="The action is clear",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_multiple_dimensions_mixed_validity(self):
        """Test multiple dimensions with some valid and some invalid."""
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "Text is clear",
                },
                "hook_strength": {
                    "value": 6,  # Invalid
                    "cites_frame_sha256": "hash1",
                    "observed": "Hook is strong",
                },
                "risk": {
                    "value": 3,
                    "cites_frame_sha256": "hash2",
                    "observed": "Risk is moderate",
                },
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1", "hash2"},
            factual_summary="Ground truth",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" in result.scores
        assert "risk" in result.scores
        assert "hook_strength" not in result.scores
        assert "hook_strength" in result.discarded
        assert len(result.scores) == 2

    def test_malformed_scores_object(self):
        raw = {"scores": "not an object"}
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert len(result.scores) == 0
        assert "all" in result.discarded

    def test_missing_scores_key(self):
        raw = {}
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert len(result.scores) == 0

    def test_score_entry_not_object(self):
        raw = {
            "scores": {
                "clarity": "not an object",  # Should be dict
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_frame_hash_wrong_type(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": 123,  # Should be string
                    "observed": "Observed",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_observed_wrong_type(self):
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": 123,  # Should be string
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded

    def test_all_dimensions_zero_is_valid(self):
        """Zero is a valid score (0..5 range)."""
        raw = {
            "scores": {
                "clarity": {
                    "value": 0,
                    "cites_frame_sha256": "hash1",
                    "observed": "No clarity at all",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Ground truth",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "clarity" in result.scores
        assert result.scores["clarity"].value == 0

    def test_all_dimensions_five_is_valid(self):
        """Five is a valid score (0..5 range)."""
        raw = {
            "scores": {
                "payoff": {
                    "value": 5,
                    "cites_frame_sha256": "hash1",
                    "observed": "Perfect payoff",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Ground truth",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        assert "payoff" in result.scores
        assert result.scores["payoff"].value == 5

    def test_provider_and_model_preserved(self):
        """Provider and model info are preserved in result."""
        raw = {
            "scores": {
                "clarity": {
                    "value": 4,
                    "cites_frame_sha256": "hash1",
                    "observed": "Clear",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="gpt4v",
            model="gpt-4-vision-20240409",
        )
        assert result.provider == "gpt4v"
        assert result.model == "gpt-4-vision-20240409"

    def test_never_zero_invalid_dimension(self):
        """Invalid dimensions are discarded, never zeroed."""
        raw = {
            "scores": {
                "clarity": {
                    "value": -5,  # Invalid
                    "cites_frame_sha256": "hash1",
                    "observed": "Text",
                }
            }
        }
        result = validate_judgement(
            raw,
            verified_frame_hashes={"hash1"},
            factual_summary="Factual",
            provider="claude",
            model="claude-3-5-sonnet-20241022",
        )
        # Dimension should be discarded, not present with value 0
        assert "clarity" not in result.scores
        assert "clarity" in result.discarded
