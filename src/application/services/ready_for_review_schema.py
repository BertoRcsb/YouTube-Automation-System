"""Schema adapter for v2 ↔ v3 ready_for_review.json format compatibility.

The v3 live-graph path produces documents with a different schema than v2:
- v3 is missing: `payload_sha256`, `approved_candidates`
- v2 includes these for upload workflow compatibility

This adapter normalizes v3 documents to v2 format so that the existing
upload_approved_live_short.py script can consume them without modification.

The v2 schema is immutable once approved documents are in circulation
(payload_sha256 is used for dedup), so we normalize only the output of v3,
never the input or existing v2 documents.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any


def normalize_v3_to_v2(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Convert v3 ready_for_review.json to v2 format.

    Args:
        doc: v3-format ready_for_review document (from live-graph).

    Returns:
        v2-format document with payload_sha256 and approved_candidates.

    Raises:
        ValueError: If doc is missing required fields or is already v2.
    """
    if not isinstance(doc, Mapping):
        raise ValueError("Document must be a mapping")

    # Detect format: v3 has schema_version=2 and approved_candidates but lacks payload_sha256
    schema_version = doc.get("schema_version")
    if schema_version != 2:
        raise ValueError(f"Expected schema_version=2, got {schema_version}")

    live_id = doc.get("live_id")
    if not live_id:
        raise ValueError("Document must have live_id")

    approved = doc.get("approved_candidates")
    if approved is None:
        raise ValueError("Document must have approved_candidates field")
    if not isinstance(approved, list):
        raise ValueError("approved_candidates must be a list")

    # Check if it's already v2: v2 has payload_sha256
    if "payload_sha256" in doc:
        raise ValueError("Document already contains payload_sha256; not a v3 document")

    # v3 format: has approved_candidates but lacks payload_sha256
    # Compute payload_sha256 as v2 expects: hash of source + research + approved
    source_sha256 = doc.get("source_sha256", "")
    research = _extract_research(doc)
    music_licenses = doc.get("music_license_manifest", {})

    payload_hash = _canonical_hash(
        {
            "source_sha256": source_sha256,
            "research": research,
            "approved": approved,
            "music_license_manifest": music_licenses or {},
        }
    )

    # Build v2 document, preserving all input fields and adding payload_sha256
    result = dict(doc)
    result["payload_sha256"] = payload_hash
    result["approved_count"] = len(approved)

    return result


def _extract_research(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Extract research evidence from a ready_for_review document.

    Returns an empty dict if no research is embedded.
    """
    research = doc.get("research", {})
    if isinstance(research, dict):
        return dict(research)
    return {}


def _canonical_hash(obj: Any) -> str:
    """Compute a canonical SHA256 hash of an object.

    Uses JSON with sorted keys for deterministic hashing.
    """
    import json

    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = ["normalize_v3_to_v2"]
