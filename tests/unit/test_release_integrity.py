import pytest

from src.application.workflow.release import DryRunGuard, DryRunViolation, ReleaseBuilder


def artifacts():
    return {
        name: {"value": name} for name in ("video", "metadata", "thumbnail", "timeline", "evidence")
    }


def test_release_is_reproducible_and_detects_mutation():
    builder = ReleaseBuilder("spec-hash")
    original = artifacts()
    release = builder.build("release-1", original)
    assert builder.verify(release, original)
    original["metadata"]["value"] = "changed"
    assert not builder.verify(release, original)


def test_release_requires_all_artifacts():
    with pytest.raises(ValueError, match="thumbnail"):
        ReleaseBuilder("spec").build("release", {"video": 1, "metadata": 2})


def test_dry_run_blocks_remote_write():
    with pytest.raises(DryRunViolation):
        DryRunGuard().assert_remote_write_allowed()
