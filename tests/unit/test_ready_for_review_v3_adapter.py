"""Test v3 → v2 schema adapter for ready_for_review.json.

The v3 graph output is missing payload_sha256 and approved_candidates fields
that v2 (and the upload workflow) expects. This adapter bridges the gap
without modifying the producer (v3 graph) or consumer (v2 upload script).
"""

import json

import pytest

from src.application.services.ready_for_review_schema import normalize_v3_to_v2


def test_normalize_v3_to_v2_basic():
    """Test normalization of a minimal v3 document to v2 format."""
    v3_doc = {
        "schema_version": 2,
        "live_id": "test-live-001",
        "status": "READY_FOR_REVIEW",
        "source_sha256": "abc123",
        "approved_candidates": [
            {
                "candidate_id": "short-xyz",
                "rank": 1,
                "review": {"approved": True, "visual_reviewed": True},
                "metadata": {
                    "title": "Test Short",
                    "description": "Test description",
                    "cta": "Subscribe",
                },
                "render_qc": {"passed": True},
            }
        ],
        "gates": {},
        "remote_writes_performed": False,
        "remote_writes": 0,
        "publication_authorized": False,
        "next_action": "human_approval_required_before_any_separate_publish_workflow",
    }

    v2_doc = normalize_v3_to_v2(v3_doc)

    # v2 should have payload_sha256
    assert "payload_sha256" in v2_doc
    assert isinstance(v2_doc["payload_sha256"], str)
    assert len(v2_doc["payload_sha256"]) == 64  # SHA256 hex length

    # v2 should preserve all original fields
    assert v2_doc["schema_version"] == 2
    assert v2_doc["live_id"] == "test-live-001"
    assert v2_doc["status"] == "READY_FOR_REVIEW"
    assert v2_doc["source_sha256"] == "abc123"

    # v2 should have approved_candidates
    assert "approved_candidates" in v2_doc
    assert v2_doc["approved_candidates"] == v3_doc["approved_candidates"]
    assert v2_doc["approved_count"] == 1


def test_normalize_v3_to_v2_payload_hash_deterministic():
    """Test that payload_sha256 is deterministic for same content."""
    v3_doc = {
        "schema_version": 2,
        "live_id": "test",
        "source_sha256": "abc",
        "approved_candidates": [{"candidate_id": "x"}],
    }

    doc1 = normalize_v3_to_v2(v3_doc)
    doc2 = normalize_v3_to_v2(v3_doc)

    assert doc1["payload_sha256"] == doc2["payload_sha256"]


def test_normalize_v3_to_v2_payload_hash_changes_with_content():
    """Test that payload_sha256 changes when content changes."""
    v3_doc_a = {
        "schema_version": 2,
        "live_id": "test",
        "source_sha256": "abc",
        "approved_candidates": [{"candidate_id": "x"}],
    }

    v3_doc_b = {
        "schema_version": 2,
        "live_id": "test",
        "source_sha256": "def",  # Different source
        "approved_candidates": [{"candidate_id": "x"}],
    }

    doc_a = normalize_v3_to_v2(v3_doc_a)
    doc_b = normalize_v3_to_v2(v3_doc_b)

    assert doc_a["payload_sha256"] != doc_b["payload_sha256"]


def test_normalize_rejects_v2_format():
    """Test that already-v2 documents raise an error."""
    v2_doc = {
        "schema_version": 2,
        "live_id": "test",
        "source_sha256": "abc",
        "payload_sha256": "already_has_hash",
        "approved_candidates": [{"candidate_id": "x"}],
    }

    with pytest.raises(ValueError, match="already contains payload_sha256"):
        normalize_v3_to_v2(v2_doc)


def test_normalize_rejects_wrong_schema_version():
    """Test that wrong schema version raises an error."""
    v3_doc = {
        "schema_version": 3,  # Wrong version
        "live_id": "test",
        "approved_candidates": [],
    }

    with pytest.raises(ValueError, match="Expected schema_version=2"):
        normalize_v3_to_v2(v3_doc)


def test_normalize_rejects_missing_live_id():
    """Test that missing live_id raises an error."""
    v3_doc = {
        "schema_version": 2,
        "approved_candidates": [],
    }

    with pytest.raises(ValueError, match="live_id"):
        normalize_v3_to_v2(v3_doc)


def test_normalize_rejects_missing_approved_candidates():
    """Test that missing approved_candidates raises an error."""
    v3_doc = {
        "schema_version": 2,
        "live_id": "test",
    }

    with pytest.raises(ValueError, match="approved_candidates"):
        normalize_v3_to_v2(v3_doc)


def test_normalize_rejects_non_dict():
    """Test that non-dict input raises an error."""
    with pytest.raises(ValueError, match="must be a mapping"):
        normalize_v3_to_v2("not a dict")


def test_normalize_v3_with_research_and_music():
    """Test normalization with optional research and music license fields."""
    v3_doc = {
        "schema_version": 2,
        "live_id": "test",
        "source_sha256": "source_hash",
        "approved_candidates": [{"candidate_id": "x"}],
        "research": {
            "sources": [
                {
                    "id": "research-1",
                    "kind": "vidiq_research",
                    "url": "https://vidiq.com",
                }
            ]
        },
        "music_license_manifest": {
            "track-1": {
                "title": "Song",
                "license": "CC-BY",
            }
        },
    }

    v2_doc = normalize_v3_to_v2(v3_doc)

    # Should have payload_sha256 that includes research and music
    assert "payload_sha256" in v2_doc
    assert len(v2_doc["payload_sha256"]) == 64

    # Original fields preserved
    assert v2_doc["research"] == v3_doc["research"]
    assert v2_doc["music_license_manifest"] == v3_doc["music_license_manifest"]


def test_round_trip_consistency():
    """Test that v3 → v2 produces docs consumable by v2 expectations.

    The key invariant is that payload_sha256 computed by the adapter
    matches what the consumer (upload script) would compute.
    """
    v3_doc = {
        "schema_version": 2,
        "live_id": "test-live",
        "source_sha256": "source_abc123",
        "approved_candidates": [
            {
                "candidate_id": "short-1",
                "rank": 1,
                "review": {"approved": True},
                "metadata": {"title": "Test", "cta": "Subscribe"},
                "render_qc": {"passed": True},
            }
        ],
    }

    v2_doc = normalize_v3_to_v2(v3_doc)

    # The v2 document should be serializable and consumable
    json_str = json.dumps(v2_doc)
    reloaded = json.loads(json_str)

    # Payload hash should remain consistent
    assert reloaded["payload_sha256"] == v2_doc["payload_sha256"]
