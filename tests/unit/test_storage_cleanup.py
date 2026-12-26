from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from click.testing import CliRunner

from src.application.services.storage_cleanup import (
    CleanupPolicy,
    StorageCleanup,
    cleanup_after_analyze,
    cleanup_after_render,
    maybe_cleanup_after_publish,
    verify_remote_publication,
)
from src.interfaces.cli.storage_commands import storage_group

pytestmark = pytest.mark.unit


@dataclass
class FakeStore:
    state: dict[str, Any] = field(default_factory=dict)
    run_id: str = "run-1"
    dir: Path | None = None
    path: Path | None = None

    def get(self, key: str, default: Any = None) -> Any:
        return self.state.get("outputs", {}).get(key, default)

    def put(self, key: str, value: Any) -> None:
        self.state.setdefault("outputs", {})[key] = value
        self.save()

    def done(self, step: str) -> bool:
        return str(self.state.get("steps", {}).get(step, {}).get("status", "PENDING")) in {
            "DONE",
            "SKIPPED",
        }

    def save(self) -> None:
        if self.path is not None:
            self.path.write_text(json.dumps(self.state, default=str))


def _eligible_store(**overrides) -> FakeStore:
    state = {
        "outputs": {
            "youtube_video_id": "vid-1",
            "remote_fingerprint": {"video_id": "vid-1"},
            "render_probe": {"duration_seconds": 100.0},
        },
        "steps": {
            "VERIFY_PUBLIC": {"status": "DONE"},
            "MONITOR_BASELINE": {"status": "DONE"},
            "VERIFY_THUMBNAIL": {"status": "DONE"},
        },
        "approval": {"approved": True},
    }
    state.update(overrides)
    return FakeStore(state=state)


def _eligible_details_status():
    details = {"duration_seconds": 100.0}
    status = {
        "processing_status": "succeeded",
        "upload_status": "processed",
        "privacy_status": "public",
    }
    return details, status


# --- CleanupPolicy.from_env ---------------------------------------------


def test_policy_from_env_defaults():
    policy = CleanupPolicy.from_env({})
    assert policy.after_publish is True
    assert policy.mode == "delete"
    assert policy.grace_hours == 0.0
    assert policy.source_roots == ()


@pytest.mark.parametrize(
    "raw,expected",
    [("1", True), ("true", True), ("YES", True), ("on", True), ("0", False), ("no", False)],
)
def test_policy_from_env_bool_parsing(raw, expected):
    policy = CleanupPolicy.from_env({"STORAGE_CLEANUP_AFTER_PUBLISH": raw})
    assert policy.after_publish is expected


def test_policy_from_env_respects_vars():
    env = {
        "STORAGE_CLEANUP_AFTER_PUBLISH": "false",
        "STORAGE_CLEANUP_GRACE_HOURS": "2.5",
        "STORAGE_CLEANUP_MODE": "archive",
        "STORAGE_CLEANUP_INTERMEDIATES_EAGER": "no",
        "STORAGE_CLEANUP_SOURCE_ROOTS": "/a/b:/c/d",
        "STORAGE_CLEANUP_ABANDONED_DAYS": "7",
        "STORAGE_ARCHIVE_TTL_DAYS": "10",
    }
    policy = CleanupPolicy.from_env(env)
    assert policy.after_publish is False
    assert policy.grace_hours == 2.5
    assert policy.mode == "archive"
    assert policy.eager_intermediates is False
    assert policy.source_roots == (Path("/a/b"), Path("/c/d"))
    assert policy.abandoned_days == 7
    assert policy.archive_ttl_days == 10


# --- verify_remote_publication -------------------------------------------


def test_verify_remote_publication_all_pass():
    store = _eligible_store()
    details, status = _eligible_details_status()
    eligible, reasons = verify_remote_publication(store, details, status)
    assert eligible is True
    assert reasons == []


def test_verify_remote_publication_no_fingerprint():
    store = _eligible_store()
    store.state["outputs"].pop("remote_fingerprint")
    details, status = _eligible_details_status()
    eligible, reasons = verify_remote_publication(store, details, status)
    assert eligible is False
    assert "NO_REMOTE_FINGERPRINT" in reasons


def test_verify_remote_publication_fingerprint_mismatch():
    store = _eligible_store()
    store.state["outputs"]["remote_fingerprint"] = {"video_id": "other"}
    details, status = _eligible_details_status()
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "FINGERPRINT_VIDEO_ID_MISMATCH" in reasons


def test_verify_remote_publication_steps_incomplete():
    store = _eligible_store()
    store.state["steps"]["VERIFY_PUBLIC"] = {"status": "PENDING"}
    details, status = _eligible_details_status()
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "REMOTE_STEPS_INCOMPLETE" in reasons


def test_verify_remote_publication_processing_not_succeeded():
    store = _eligible_store()
    details, status = _eligible_details_status()
    status["processing_status"] = "failed"
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "PROCESSING_NOT_SUCCEEDED" in reasons


def test_verify_remote_publication_duration_mismatch():
    store = _eligible_store()
    details, status = _eligible_details_status()
    details["duration_seconds"] = 50.0
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "DURATION_MISMATCH" in reasons


def test_verify_remote_publication_thumbnail_not_verified():
    store = _eligible_store()
    store.state["steps"].pop("VERIFY_THUMBNAIL")
    details, status = _eligible_details_status()
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "THUMBNAIL_NOT_VERIFIED" in reasons


def test_verify_remote_publication_invalid_privacy():
    store = _eligible_store()
    details, status = _eligible_details_status()
    status["privacy_status"] = "deleted"
    eligible, reasons = verify_remote_publication(store, details, status)
    assert "INVALID_PRIVACY_STATUS" in reasons


def test_verify_remote_publication_multiple_failures():
    store = _eligible_store()
    store.state["outputs"].pop("remote_fingerprint")
    details, status = _eligible_details_status()
    status["privacy_status"] = "deleted"
    eligible, reasons = verify_remote_publication(store, details, status)
    assert eligible is False
    assert "NO_REMOTE_FINGERPRINT" in reasons
    assert "INVALID_PRIVACY_STATUS" in reasons
    assert len(reasons) >= 2


# --- _confine --------------------------------------------------------------


def test_confine_inside_storage_root(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    inside = root / "foo.mp4"
    inside.write_bytes(b"x")
    cleanup = StorageCleanup(root, CleanupPolicy())
    ok, reason = cleanup._confine(inside)
    assert ok is True


def test_confine_outside_storage_root_no_source_roots(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"x")
    cleanup = StorageCleanup(root, CleanupPolicy())
    ok, reason = cleanup._confine(outside)
    assert ok is False
    assert reason == "OUTSIDE_STORAGE_ROOT"


def test_confine_outside_but_allowed_source_root(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    allowed_dir = tmp_path / "sources"
    allowed_dir.mkdir()
    outside = allowed_dir / "outside.mp4"
    outside.write_bytes(b"x")
    cleanup = StorageCleanup(root, CleanupPolicy(source_roots=(allowed_dir,)))
    ok, reason = cleanup._confine(outside)
    assert ok is True


def test_confine_symlink_refused(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    target = root / "real.mp4"
    target.write_bytes(b"x")
    link = root / "link.mp4"
    os.symlink(target, link)
    cleanup = StorageCleanup(root, CleanupPolicy())
    ok, reason = cleanup._confine(link)
    assert ok is False
    assert reason == "SYMLINK_REFUSED"


# --- plan_intermediates ------------------------------------------------


def test_plan_intermediates(tmp_path: Path):
    root = tmp_path / "storage"
    run_id = "run-1"
    work_dir = root / "rendered" / run_id / "work"
    work_dir.mkdir(parents=True)
    seg = work_dir / "seg_0000.mp4"
    seg.write_bytes(b"segdata")
    concat = work_dir / "concat_list.txt"
    concat.write_text("file seg_0000.mp4")

    audio_dir = root / "working" / run_id
    audio_dir.mkdir(parents=True)
    audio = audio_dir / "audio.wav"
    audio.write_bytes(b"wavdata")

    proxy_partial = audio_dir / "proxy_video.partial.mp4"
    proxy_partial.write_bytes(b"partial")

    store = FakeStore(run_id=run_id, state={"steps": {"RENDER": {"status": "DONE"}}})
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_intermediates(store)
    kinds = {item.kind for item in items}
    assert "render_work" in kinds
    assert "audio_wav" in kinds
    assert "proxy_video" in kinds
    for item in items:
        assert item.action == "delete"
        assert item.size_bytes > 0


# --- plan_after_publish --------------------------------------------------


def test_plan_after_publish_inside_and_outside(tmp_path: Path):
    root = tmp_path / "storage"
    run_id = "run-1"
    rendered_dir = root / "rendered" / run_id
    rendered_dir.mkdir(parents=True)
    rendered_file = rendered_dir / "final.mp4"
    rendered_file.write_bytes(b"finalvideo")

    inside_input = root / "incoming" / "src.mp4"
    inside_input.parent.mkdir(parents=True)
    inside_input.write_bytes(b"src")

    store = FakeStore(
        run_id=run_id,
        state={"outputs": {"rendered_file": str(rendered_file)}, "input": str(inside_input)},
    )
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_after_publish(store)
    rendered_items = [i for i in items if i.kind == "rendered_final"]
    assert len(rendered_items) == 1
    assert rendered_items[0].action == "delete"
    assert rendered_items[0].sha256 is not None

    input_items = [i for i in items if i.kind == "original_input"]
    assert len(input_items) == 1
    assert input_items[0].action == "delete"


def test_plan_after_publish_outside_input_is_skipped(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    outside_input = tmp_path / "outside_src.mp4"
    outside_input.write_bytes(b"outside")

    store = FakeStore(run_id="run-1", state={"outputs": {}, "input": str(outside_input)})
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = cleanup.plan_after_publish(store)
    input_items = [i for i in items if i.kind == "original_input"]
    assert len(input_items) == 1
    assert input_items[0].action == "skip"
    assert input_items[0].reason == "SOURCE_OUTSIDE_ALLOWED_ROOTS"


# --- execute -----------------------------------------------------------


def test_execute_dry_run_untouched(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    f = root / "f.mp4"
    f.write_bytes(b"data")
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = [cleanup._plain_item(f, "rendered_final", "delete")]
    report = cleanup.execute(items, dry_run=True)
    assert f.exists()
    assert report.dry_run is True


def test_execute_delete_real(tmp_path: Path):
    root = tmp_path / "storage"
    run_dir = root / "pipeline_runs" / "run-1"
    run_dir.mkdir(parents=True)
    f = root / "f.mp4"
    f.write_bytes(b"data1234")
    store = FakeStore(
        run_id="run-1", dir=run_dir, path=run_dir / "state.json", state={"outputs": {}}
    )
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = [cleanup._plain_item(f, "rendered_final", "delete")]
    report = cleanup.execute(items, dry_run=False, store=store)
    assert not f.exists()
    assert report.freed_bytes == 8
    assert "cleanup" in store.state["outputs"]
    assert (run_dir / "CLEANUP.json").exists()


def test_execute_archive_mode(tmp_path: Path):
    root = tmp_path / "storage"
    root.mkdir()
    f = root / "f.mp4"
    f.write_bytes(b"archiveme")
    policy = CleanupPolicy(mode="archive")
    cleanup = StorageCleanup(root, policy)
    items = [cleanup._plain_item(f, "rendered_final", "archive")]
    report = cleanup.execute(items, dry_run=False)
    assert not f.exists()
    archive_root = root / "archive" / "unknown"
    assert archive_root.exists()
    archived_files = list(archive_root.rglob("f.mp4"))
    assert len(archived_files) == 1
    assert archived_files[0].read_bytes() == b"archiveme"


def test_execute_permission_denied(tmp_path: Path, monkeypatch):
    root = tmp_path / "storage"
    root.mkdir()
    f = root / "f.mp4"
    f.write_bytes(b"data")
    cleanup = StorageCleanup(root, CleanupPolicy())
    items = [cleanup._plain_item(f, "rendered_final", "delete")]

    def raise_perm(self):
        raise PermissionError("nope")

    monkeypatch.setattr(Path, "unlink", raise_perm)
    report = cleanup.execute(items, dry_run=False)
    assert report.freed_bytes == 0
    assert any("PERMISSION_DENIED" in err for err in report.errors)
    assert f.exists()


# --- plan_abandoned -------------------------------------------------------


def test_plan_abandoned(tmp_path: Path):
    root = tmp_path / "storage"
    runs_root = root / "pipeline_runs"
    runs_root.mkdir(parents=True)

    fresh_dir = runs_root / "fresh-run"
    fresh_dir.mkdir()
    fresh_state = {
        "run_id": "fresh-run",
        "steps": {"RENDER": {"status": "DONE"}},
        "approval": {"approved": False},
        "outputs": {},
    }
    (fresh_dir / "state.json").write_text(json.dumps(fresh_state))

    abandoned_dir = runs_root / "abandoned-run"
    abandoned_dir.mkdir()
    abandoned_state = {
        "run_id": "abandoned-run",
        "steps": {},
        "approval": {"approved": False},
        "outputs": {},
    }
    abandoned_path = abandoned_dir / "state.json"
    abandoned_path.write_text(json.dumps(abandoned_state))
    old_time = time.time() - 30 * 86400
    os.utime(abandoned_path, (old_time, old_time))

    outside_input = tmp_path / "pytest-tmp" / "leftover.mp4"
    outside_input.parent.mkdir(parents=True)
    outside_input.write_bytes(b"leftover")
    outside_dir = runs_root / "outside-run"
    outside_dir.mkdir()
    outside_state = {
        "run_id": "outside-run",
        "steps": {},
        "approval": {"approved": False},
        "outputs": {},
        "input": str(outside_input),
    }
    outside_path = outside_dir / "state.json"
    outside_path.write_text(json.dumps(outside_state))
    os.utime(outside_path, (old_time, old_time))

    cleanup = StorageCleanup(root, CleanupPolicy())
    plan = cleanup.plan_abandoned(older_than_days=14)

    assert "fresh-run" not in plan
    assert "abandoned-run" in plan
    assert "outside-run" in plan
    outside_items = plan["outside-run"]
    skip_items = [i for i in outside_items if i.kind == "abandoned_run_media"]
    assert len(skip_items) == 1
    assert skip_items[0].action == "skip"
    assert skip_items[0].reason == "OUTSIDE_STORAGE"


# --- maybe_cleanup_after_publish ------------------------------------------


def test_maybe_cleanup_after_publish_eligible(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    root = tmp_path / "storage"
    run_dir = root / "pipeline_runs" / "run-1"
    run_dir.mkdir(parents=True)
    rendered_dir = root / "rendered" / "run-1"
    rendered_dir.mkdir(parents=True)
    rendered_file = rendered_dir / "final.mp4"
    rendered_file.write_bytes(b"video")

    store = _eligible_store()
    store.dir = run_dir
    store.path = run_dir / "state.json"
    store.state["outputs"]["rendered_file"] = str(rendered_file)

    details, status = _eligible_details_status()
    yt = AsyncMock()
    yt.get_video_details = AsyncMock(return_value=details)
    yt.get_video_status = AsyncMock(return_value=status)

    policy = CleanupPolicy(grace_hours=0.0)
    report = asyncio.run(maybe_cleanup_after_publish(store, yt, policy=policy))
    assert report.dry_run is False
    assert report.verification["eligible"] is True
    assert not rendered_file.exists()


def test_maybe_cleanup_after_publish_not_eligible(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    store = _eligible_store()
    store.state["outputs"].pop("remote_fingerprint")
    details, status = _eligible_details_status()
    yt = AsyncMock()
    yt.get_video_details = AsyncMock(return_value=details)
    yt.get_video_status = AsyncMock(return_value=status)

    report = asyncio.run(maybe_cleanup_after_publish(store, yt, policy=CleanupPolicy()))
    assert report.verification["eligible"] is False
    assert "NO_REMOTE_FINGERPRINT" in report.verification["reasons"]
    assert report.items == []


def test_maybe_cleanup_after_publish_exception_is_swallowed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    store = _eligible_store()
    yt = AsyncMock()
    yt.get_video_details = AsyncMock(side_effect=RuntimeError("boom"))
    yt.get_video_status = AsyncMock(return_value={})

    report = asyncio.run(maybe_cleanup_after_publish(store, yt, policy=CleanupPolicy()))
    assert report.dry_run is True
    assert any("boom" in err for err in report.errors)


# --- safety invariant -----------------------------------------------------


def test_source_has_no_youtube_mutation_patterns():
    source = Path("src/application/services/storage_cleanup.py").read_text()
    forbidden = [
        "videos().delete",
        ".delete_video",
        "yt.delete",
        "yt.update_video",
        "yt.upload_video",
        "yt.set_thumbnail",
    ]
    for pattern in forbidden:
        assert pattern not in source, f"forbidden pattern found: {pattern}"
    # The only methods ever invoked on the `yt` parameter are the two
    # read-only lookups.
    import re

    calls = set(re.findall(r"\byt\.(\w+)\(", source))
    assert calls <= {"get_video_details", "get_video_status"}


# --- cleanup_after_render / cleanup_after_analyze -------------------------


def test_cleanup_after_render(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    root = tmp_path / "storage"
    run_id = "run-1"
    work_dir = root / "rendered" / run_id / "work"
    work_dir.mkdir(parents=True)
    seg = work_dir / "seg_0000.mp4"
    seg.write_bytes(b"seg")

    store = FakeStore(run_id=run_id, state={"steps": {"RENDER": {"status": "DONE"}}})
    report = cleanup_after_render(store, work_dir, policy=CleanupPolicy())
    assert report is not None
    assert not seg.exists()


def test_cleanup_after_render_disabled(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    root = tmp_path / "storage"
    run_id = "run-1"
    work_dir = root / "rendered" / run_id / "work"
    work_dir.mkdir(parents=True)
    seg = work_dir / "seg_0000.mp4"
    seg.write_bytes(b"seg")

    store = FakeStore(run_id=run_id, state={"steps": {"RENDER": {"status": "DONE"}}})
    report = cleanup_after_render(store, work_dir, policy=CleanupPolicy(eager_intermediates=False))
    assert report is None
    assert seg.exists()


def test_cleanup_after_analyze(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    root = tmp_path / "storage"
    run_id = "run-1"
    working_dir = root / "working" / run_id
    working_dir.mkdir(parents=True)
    audio = working_dir / "audio.wav"
    audio.write_bytes(b"audio")

    store = FakeStore(run_id=run_id, state={})
    report = cleanup_after_analyze(store, working_dir, policy=CleanupPolicy())
    assert report is not None
    assert not audio.exists()


def test_cleanup_after_analyze_disabled(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    root = tmp_path / "storage"
    run_id = "run-1"
    working_dir = root / "working" / run_id
    working_dir.mkdir(parents=True)
    audio = working_dir / "audio.wav"
    audio.write_bytes(b"audio")

    store = FakeStore(run_id=run_id, state={})
    report = cleanup_after_analyze(
        store, working_dir, policy=CleanupPolicy(eager_intermediates=False)
    )
    assert report is None
    assert audio.exists()


# --- CLI smoke tests -------------------------------------------------------


def test_cli_usage_smoke(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    (tmp_path / "storage" / "rendered").mkdir(parents=True)
    (tmp_path / "storage" / "rendered" / "f.mp4").write_bytes(b"x" * 100)
    runner = CliRunner()
    result = runner.invoke(storage_group, ["usage"])
    assert result.exit_code == 0


def test_cli_cleanup_no_flags_exits_1(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    runner = CliRunner()
    result = runner.invoke(storage_group, ["cleanup"])
    assert result.exit_code == 1


def test_cli_cleanup_sweep_abandoned_dry_run(tmp_path: Path, monkeypatch):
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_PATH", str(storage_root))
    runs_root = storage_root / "pipeline_runs" / "abandoned-run"
    runs_root.mkdir(parents=True)
    state = {"run_id": "abandoned-run", "steps": {}, "approval": {"approved": False}, "outputs": {}}
    state_path = runs_root / "state.json"
    state_path.write_text(json.dumps(state))
    old_time = time.time() - 30 * 86400
    os.utime(state_path, (old_time, old_time))

    runner = CliRunner()
    result = runner.invoke(storage_group, ["cleanup", "--sweep-abandoned", "--dry-run"])
    assert result.exit_code == 0
    assert state_path.exists()
