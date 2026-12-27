"""Audit the actual pytest collection without executing tests or remote calls."""

import re
from collections import Counter
from pathlib import Path

import pytest

CATEGORIES = frozenset({"unit", "integration", "api", "e2e"})
TEST_ROOT = Path(__file__).resolve().parents[1] / "tests"

_POLICY = "tests/unit/test_legacy_publication_local_contracts.py::TestLocalPublicationPolicy::"
_READBACK = (
    "tests/unit/test_legacy_publication_local_contracts.py::TestLocalCurrentReleaseReadback::"
)
_VIDIQ = "tests/unit/test_legacy_publication_local_contracts.py::TestLocalVidIQCreditPolicy::"
_GUARD = "tests/e2e/test_local_publication_guards_real.py::"
_RELEASE = "tests/integration/test_release_readiness_real.py::"
_ARCHITECTURE = (
    _POLICY + "test_legacy_entrypoint_persists_attempt_and_gates_every_stage_before_finalization"
)
_UPLOAD = _POLICY + "test_upload_refuses_failed_timeout_and_missing_readback"
_CURRENT = _READBACK + "test_stale_receipts_cannot_substitute_current_verification"
_PRIVACY = _POLICY + "test_unverified_privacy_rollback_is_failure_not_success"
# The key is the exact former test function. The values are LOCAL proofs only.
PUBLICATION_REPLACEMENTS = {
    "test_processing_failed_blocks_public": (_UPLOAD, _ARCHITECTURE),
    "test_processing_timeout_blocks_public": (
        _UPLOAD,
        _POLICY + "test_actual_receipt_value_object_does_not_lose_identity_when_rejected",
        _ARCHITECTURE,
    ),
    "test_metadata_mismatch_blocks_public": (
        _POLICY + "test_metadata_and_rollback_snapshot_comparison_rejects_changed_fields",
        _CURRENT,
        _ARCHITECTURE,
    ),
    "test_thumbnail_verify_fail_blocks_public": (
        _POLICY + "test_thumbnail_url_comparison_is_not_image_attestation",
        _CURRENT,
        _GUARD + "test_native_render_quality_refusal_blocks_approval_and_upload",
        _ARCHITECTURE,
    ),
    "test_public_readback_fail_rolls_back": (_PRIVACY, _CURRENT, _ARCHITECTURE),
    "test_rollback_fail_marks_failed": (_PRIVACY, _CURRENT, _ARCHITECTURE),
    "test_vidiq_unavailable_degrades": (
        _POLICY
        + "test_unavailable_vidiq_preserves_degradation_reason_without_evidence_fabrication",
        _GUARD + "test_vidiq_local_credit_guard_refuses_without_key_balance_or_approval",
    ),
    "test_vidiq_insufficient_credits_degrades": (
        _VIDIQ + "test_insufficient_credits_refused_without_network_or_debit",
        _GUARD + "test_vidiq_local_credit_guard_refuses_without_key_balance_or_approval",
    ),
    "test_publish_local_golden_path": (
        _RELEASE
        + "ReleaseArtifactsAndLedgerTests::test_native_media_release_binds_each_real_artifact_and_local_order",
        _RELEASE
        + "RealCliReleaseReadinessTests::test_max_preparation_review_and_fail_closed_order_boundary",
    ),
}
_RETIRED_PUBLICATION_FILES = {
    "tests/e2e/test_publish_local_failures.py",
    "tests/e2e/test_publish_local_golden_path.py",
}


def audit_publication_replacements(nodeids: set[str]) -> list[str]:
    errors = []
    required = {node for nodes in PUBLICATION_REPLACEMENTS.values() for node in nodes}
    for node in sorted(required - nodeids):
        errors.append(f"Mandatory local publication replacement missing from collection: {node}")
    for node in nodeids:
        if node.split("::", 1)[0] in _RETIRED_PUBLICATION_FILES:
            errors.append(f"Retired simulated publication test unexpectedly collected: {node}")
    workflow = (TEST_ROOT.parent / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    job = re.search(r"^  test-real-local:\n(.*?)(?=^  [\w-]+:|\Z)", workflow, re.M | re.S)
    if job is None or "--noconftest" not in job[1] or "continue-on-error" in job[1]:
        errors.append("Mandatory --noconftest real-local CI gate missing or weakened")
    else:
        files = set(job[1].split())
        for path in sorted({node.split("::", 1)[0] for node in required} - files):
            errors.append(
                f"Mandatory local publication contract file missing from real-local CI: {path}"
            )
    for path in _RETIRED_PUBLICATION_FILES:
        if path in workflow:
            errors.append(f"CI references retired simulated publication file: {path}")
    print(
        f"Local publication replacement audit: {len(PUBLICATION_REPLACEMENTS)} former cases, {len(required)} mandatory local nodes; external acceptance NOT_RUN"
    )
    return errors


_DAILY_CONTEXT_FILE = "tests/integration/test_daily_context_pending_real.py"
_DAILY_CONTEXT_REQUIRED = frozenset(
    f"{_DAILY_CONTEXT_FILE}::{name}"
    for name in (
        "test_daily_prepare_pending_map_and_mission_do_not_assert_previous_live",
        "test_next_context_pending_survives_prepare_and_explicit_confirmation",
        "test_textual_map_disagreement_fails_closed_at_daily_entrypoint",
    )
)
_COMPLETED_LIVE_FILE = "tests/unit/test_completed_live_evidence.py"


def audit_editorial_regressions(nodeids: set[str]) -> list[str]:
    """Keep the real CLI and completed-live evidence regressions in CI."""
    errors = [
        f"Mandatory daily context regression missing from collection: {node}"
        for node in sorted(_DAILY_CONTEXT_REQUIRED - nodeids)
    ]
    if not any(node.startswith(f"{_COMPLETED_LIVE_FILE}::") for node in nodeids):
        errors.append("Completed-live evidence regression missing from unit collection")
    workflow = (TEST_ROOT.parent / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    job = re.search(r"^  test-real-local:\n(.*?)(?=^  [\w-]+:|\Z)", workflow, re.M | re.S)
    if (
        job is None
        or "--noconftest" not in job[1]
        or "continue-on-error" in job[1]
        or _DAILY_CONTEXT_FILE not in set(job[1].split())
    ):
        errors.append("Mandatory daily context real-local --noconftest CI gate missing or weakened")
    print(
        f"Editorial regression audit: {len(_DAILY_CONTEXT_REQUIRED)} mandatory real CLI nodes; completed-live unit evidence"
    )
    return errors


class CollectionAudit:
    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()
        self.errors: list[str] = []
        self.nodeids: set[str] = set()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        for item in session.items:
            relative = item.path.resolve().relative_to(TEST_ROOT.resolve())
            expected = relative.parts[0]
            _, separator, suffix = item.nodeid.partition("::")
            self.nodeids.add(f"tests/{relative.as_posix()}{separator}{suffix}")
            actual = {mark.name for mark in item.iter_markers()} & CATEGORIES
            if expected not in CATEGORIES or actual != {expected}:
                self.errors.append(f"{item.nodeid}: expected {expected!r}, got {sorted(actual)}")
            else:
                self.counts[expected] += 1


def main() -> int:
    audit = CollectionAudit()
    result = pytest.main(
        ["--collect-only", "-qq", "-o", "addopts=", str(TEST_ROOT)],
        plugins=[audit],
    )
    if result != pytest.ExitCode.OK:
        return int(result)
    audit.errors.extend(audit_publication_replacements(audit.nodeids))
    audit.errors.extend(audit_editorial_regressions(audit.nodeids))
    for error in audit.errors:
        print(error)
    print(f"Pytest partitions: {dict(sorted(audit.counts.items()))}")
    if audit.errors or set(audit.counts) != CATEGORIES:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
