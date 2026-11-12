"""
Unit tests for artifact_classifier.py (T09 retention policy).

Coverage:
- Each DURABLE_KEYWORD classifies as DURABLE in isolation
- Each TRANSIENT_KEYWORD classifies as TRANSIENT in isolation
- Unknown name raises UnclassifiedArtifactError
- Classification via path works even with generic logical_name
- Ambiguous case (both keywords present) resolves to TRANSIENT (cache beats pattern)
"""

import pytest

from src.application.services.retention.artifact_classifier import (
    DURABLE_KEYWORDS,
    TRANSIENT_KEYWORDS,
    UnclassifiedArtifactError,
    classify_artifact,
)


class TestDurableKeywords:
    """Each DURABLE_KEYWORD should classify as DURABLE."""

    @pytest.mark.parametrize("keyword", DURABLE_KEYWORDS)
    def test_each_durable_keyword_classifies_as_durable(self, keyword):
        """Verify each durable keyword in isolation results in DURABLE classification."""
        result = classify_artifact(logical_name=keyword)
        assert result == "DURABLE", f"Keyword {keyword!r} should classify as DURABLE"

    def test_durable_keyword_in_compound_name(self):
        """Test DURABLE keyword in a compound name."""
        result = classify_artifact(logical_name="my_strong_pattern_v1")
        assert result == "DURABLE"

    def test_durable_keyword_with_spaces_and_hyphens(self):
        """Test DURABLE keyword with spaces and hyphens normalized."""
        result = classify_artifact(logical_name="strong pattern")
        assert result == "DURABLE"
        result = classify_artifact(logical_name="strong-pattern")
        assert result == "DURABLE"


class TestTransientKeywords:
    """Each TRANSIENT_KEYWORD should classify as TRANSIENT."""

    @pytest.mark.parametrize("keyword", TRANSIENT_KEYWORDS)
    def test_each_transient_keyword_classifies_as_transient(self, keyword):
        """Verify each transient keyword in isolation results in TRANSIENT classification."""
        result = classify_artifact(logical_name=keyword)
        assert result == "TRANSIENT", f"Keyword {keyword!r} should classify as TRANSIENT"

    def test_transient_keyword_in_compound_name(self):
        """Test TRANSIENT keyword in a compound name."""
        result = classify_artifact(logical_name="my_cache_v1")
        assert result == "TRANSIENT"

    def test_transient_keyword_with_spaces_and_hyphens(self):
        """Test TRANSIENT keyword with spaces and hyphens normalized."""
        result = classify_artifact(logical_name="stack trace")
        assert result == "TRANSIENT"
        result = classify_artifact(logical_name="stack-trace")
        assert result == "TRANSIENT"


class TestUnknownArtifact:
    """Unknown artifacts should raise UnclassifiedArtifactError."""

    def test_unknown_logical_name_raises_error(self):
        """Unknown logical name should raise UnclassifiedArtifactError."""
        with pytest.raises(UnclassifiedArtifactError):
            classify_artifact(logical_name="random_thing_xyz")

    def test_unknown_name_with_none_path_raises_error(self):
        """Unknown name with path=None should raise UnclassifiedArtifactError."""
        with pytest.raises(UnclassifiedArtifactError):
            classify_artifact(logical_name="something_unknown", path=None)

    def test_unknown_name_with_empty_path_raises_error(self):
        """Unknown name with empty path should raise UnclassifiedArtifactError."""
        with pytest.raises(UnclassifiedArtifactError):
            classify_artifact(logical_name="something_unknown", path="")


class TestPathClassification:
    """Classification via path should work even with generic logical_name."""

    def test_transient_classification_via_path(self):
        """Generic logical_name but TRANSIENT keyword in path."""
        result = classify_artifact(
            logical_name="artifact_1",
            path="storage/working/run123/prompt_draft.txt",
        )
        assert result == "TRANSIENT"

    def test_durable_classification_via_path(self):
        """Generic logical_name but DURABLE keyword in path."""
        result = classify_artifact(
            logical_name="artifact_1",
            path="storage/persistent/metrics/session_hash.json",
        )
        assert result == "DURABLE"

    def test_transient_classification_via_path_normalized(self):
        """Path with spaces and hyphens should be normalized."""
        result = classify_artifact(
            logical_name="data",
            path="storage/my-cache/run 123/file.txt",
        )
        assert result == "TRANSIENT"

    def test_path_priority_over_logical_name_for_transient(self):
        """Transient keyword in path takes priority over durable in logical_name."""
        result = classify_artifact(
            logical_name="strong_pattern",
            path="storage/working/pattern_cache.json",
        )
        assert result == "TRANSIENT"


class TestAmbiguousCase:
    """When both DURABLE and TRANSIENT keywords match, TRANSIENT should win."""

    def test_pattern_cache_is_transient(self):
        """Cache in name should be TRANSIENT even though pattern is DURABLE."""
        result = classify_artifact(logical_name="pattern_cache")
        assert result == "TRANSIENT"

    def test_strong_pattern_with_checkpoint_is_transient(self):
        """Checkpoint should beat strong_pattern."""
        result = classify_artifact(logical_name="strong_pattern_checkpoint")
        assert result == "TRANSIENT"

    def test_metric_cache_is_transient(self):
        """Cache should beat metric."""
        result = classify_artifact(logical_name="metric_cache")
        assert result == "TRANSIENT"

    def test_receipt_log_is_transient(self):
        """Log should beat receipt."""
        result = classify_artifact(logical_name="publication_receipt_log")
        assert result == "TRANSIENT"


class TestErrorMessages:
    """Verify error messages contain helpful information."""

    def test_error_message_includes_logical_name(self):
        """Error message should include the logical_name that failed."""
        with pytest.raises(UnclassifiedArtifactError) as exc_info:
            classify_artifact(logical_name="unknown_xyz")
        assert "unknown_xyz" in str(exc_info.value)

    def test_error_message_includes_path_if_provided(self):
        """Error message should include the path if provided."""
        with pytest.raises(UnclassifiedArtifactError) as exc_info:
            classify_artifact(
                logical_name="unknown",
                path="unknown/file.txt",
            )
        assert "unknown" in str(exc_info.value) or "unknown/file.txt" in str(exc_info.value)


class TestNormalization:
    """Test case normalization and special character handling."""

    def test_uppercase_keywords_normalized(self):
        """Uppercase keywords should be normalized and matched."""
        result = classify_artifact(logical_name="STRONG_PATTERN")
        assert result == "DURABLE"

    def test_mixed_case_keywords_normalized(self):
        """Mixed case keywords should be normalized and matched."""
        result = classify_artifact(logical_name="Strong_Pattern")
        assert result == "DURABLE"

    def test_hyphen_to_underscore_conversion(self):
        """Hyphens should be converted to underscores."""
        result = classify_artifact(logical_name="strong-pattern")
        assert result == "DURABLE"

    def test_space_to_underscore_conversion(self):
        """Spaces should be converted to underscores."""
        result = classify_artifact(logical_name="strong pattern")
        assert result == "DURABLE"

    def test_multiple_spaces_and_hyphens(self):
        """Multiple spaces and hyphens should all be normalized."""
        result = classify_artifact(logical_name="strong - pattern - v2")
        assert result == "DURABLE"
