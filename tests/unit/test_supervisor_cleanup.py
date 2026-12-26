"""
Test suite for live_monitor_supervisor.sh cleanup behavior.

Tests verify:
1. Orphaned *.part-Frag* files are removed
2. Old _broken_attempt_* and _failed_attempt_* directories are removed
3. Protected files and directories SURVIVE cleanup (most critical test)
4. Concurrent instance prevention via flock
5. Exponential backoff calculation
"""

import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

# These shell/systemd contracts execute actual Linux commands. The mandatory
# Ubuntu CI job runs tests/unit, including every positive cleanup and flock
# case below. Native Windows instead exercises the real early refusal.
linux_only = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux/WSL supervisor integration contract"
)
windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="Native Windows supervisor refusal contract"
)


def run_bash_function(script_path, function_name, *args, tmp_dir=None, env=None):
    """Source bash script and run a function within it, capturing stdout."""
    cmd = f"""
        set -euo pipefail
        export HOME={shlex.quote(os.environ.get("HOME", "/tmp"))}
        source {shlex.quote(script_path)}
        {function_name} {" ".join(shlex.quote(str(a)) for a in args)}
    """

    cwd = tmp_dir or os.getcwd()
    env_copy = os.environ.copy()
    if env:
        env_copy.update(env)

    result = subprocess.run(
        ["bash", "-c", cmd], capture_output=True, text=True, cwd=cwd, env=env_copy, timeout=30
    )

    return result.returncode, result.stdout, result.stderr


@linux_only
def test_orphaned_fragments_removed(tmp_path):
    """Test that *.part-Frag* orphaned fragments are removed during cleanup."""

    # Setup: Create capture root with orphaned fragments
    capture_root = tmp_path / "storage" / "live_capture"
    capture_root.mkdir(parents=True)

    # Create orphaned fragment files
    orphan1 = capture_root / "test_video_1.part-Frag1"
    orphan2 = capture_root / "test_video_2.part-Frag99"
    orphan1.write_text("fragment data")
    orphan2.write_text("fragment data")

    # Verify files exist before cleanup
    assert orphan1.exists()
    assert orphan2.exists()

    # Setup supervisor script in tmp directory
    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Run cleanup via bash function
    code, stdout, stderr = run_bash_function(
        str(supervisor_script),
        "cleanup_artifacts",
        tmp_dir=str(tmp_path),
        env={"CAPTURE_ROOT": str(capture_root)},
    )

    # Verify cleanup succeeded and fragments removed
    assert code == 0, f"Cleanup failed: {stderr}"
    assert not orphan1.exists(), "Orphaned fragment should be removed"
    assert not orphan2.exists(), "Orphaned fragment should be removed"


@linux_only
def test_old_failed_attempts_removed(tmp_path):
    """Test that _broken_attempt_* and _failed_attempt_* directories older than N days are removed."""

    # Setup: Create capture root with old and recent failed attempts
    capture_root = tmp_path / "storage" / "live_capture"
    capture_root.mkdir(parents=True)

    # Create old failed attempt (3 days old - should be removed)
    old_failed = capture_root / "_failed_attempt_2026-11-03_2100"
    old_failed.mkdir()
    (old_failed / "some_data.txt").write_text("data")

    # Set mtime to 3 days ago
    old_time = time.time() - (3 * 24 * 3600)
    os.utime(old_failed, (old_time, old_time))

    # Create recent failed attempt (1 day old - should be preserved)
    recent_failed = capture_root / "_failed_attempt_2026-11-05_2100"
    recent_failed.mkdir()
    (recent_failed / "some_data.txt").write_text("data")

    # Set mtime to 1 day ago
    recent_time = time.time() - (1 * 24 * 3600)
    os.utime(recent_failed, (recent_time, recent_time))

    # Create old broken attempt
    old_broken = capture_root / "_broken_attempt_2026-11-03"
    old_broken.mkdir()
    (old_broken / "data.json").write_text("{}")
    os.utime(old_broken, (old_time, old_time))

    # Verify directories exist before cleanup
    assert old_failed.exists()
    assert recent_failed.exists()
    assert old_broken.exists()

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Run cleanup
    code, stdout, stderr = run_bash_function(
        str(supervisor_script),
        "cleanup_artifacts",
        tmp_dir=str(tmp_path),
        env={"CAPTURE_ROOT": str(capture_root), "CLEANUP_FAILED_AFTER_DAYS": "2"},
    )

    # Verify old attempts removed, recent preserved
    assert code == 0, f"Cleanup failed: {stderr}"
    assert not old_failed.exists(), "Old failed attempt should be removed"
    assert not old_broken.exists(), "Old broken attempt should be removed"
    assert recent_failed.exists(), "Recent failed attempt should be preserved"


@linux_only
def test_protected_files_survive_cleanup(tmp_path):
    """CRITICAL: Test that all protected files and directories survive cleanup."""

    # Setup: Create capture root with protected files/directories
    capture_root = tmp_path / "storage" / "live_capture"
    capture_root.mkdir(parents=True)

    # Create storage/ subdirectories for non-relative paths in protection list
    storage_root = tmp_path / "storage"
    storage_root.mkdir(exist_ok=True)

    # Create protected files in capture_root and storage_root
    protected_files = []

    # 1. cookies.txt in storage
    cookies_file = storage_root / "cookies.txt"
    cookies_file.write_text("cookie_data")
    protected_files.append(cookies_file)

    # 2. changesets/ directory in storage
    changesets_dir = storage_root / "changesets"
    changesets_dir.mkdir()
    (changesets_dir / "snapshot_001.json").write_text("{}")
    protected_files.append(changesets_dir)

    # 3. private_upload_state.*.json files in capture_root
    private_state = capture_root / "private_upload_state.abc123.json"
    private_state.write_text('{"status": "uploaded"}')
    protected_files.append(private_state)

    # 4. evidence_manifest.json in capture_root
    manifest = capture_root / "evidence_manifest.json"
    manifest.write_text('{"version": 1}')
    protected_files.append(manifest)

    # 5. ready_for_review.json in capture_root
    review = capture_root / "ready_for_review.json"
    review.write_text('{"reviews": []}')
    protected_files.append(review)

    # 6. publication_receipt.json in capture_root
    receipt = capture_root / "publication_receipt.json"
    receipt.write_text('{"published_at": "2026-11-06T12:00:00Z"}')
    protected_files.append(receipt)

    # 7. *.info.json files in capture_root
    info_json = capture_root / "source.info.json"
    info_json.write_text('{"id": "test_video", "title": "Test"}')
    protected_files.append(info_json)

    # Create some unprotected files that SHOULD be removed
    unprotected_orphan = capture_root / "video.part-Frag123"
    unprotected_orphan.write_text("orphan fragment")

    old_failed = capture_root / "_failed_attempt_2026-11-03"
    old_failed.mkdir()
    (old_failed / "metadata.json").write_text("{}")
    old_time = time.time() - (3 * 24 * 3600)
    os.utime(old_failed, (old_time, old_time))

    # Verify all files exist before cleanup
    for protected_file in protected_files:
        assert protected_file.exists(), f"Setup failed: {protected_file} should exist"
    assert unprotected_orphan.exists()
    assert old_failed.exists()

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Run cleanup
    code, stdout, stderr = run_bash_function(
        str(supervisor_script),
        "cleanup_artifacts",
        tmp_dir=str(tmp_path),
        env={"CAPTURE_ROOT": str(capture_root), "CLEANUP_FAILED_AFTER_DAYS": "2"},
    )

    # CRITICAL ASSERTIONS: Protected files must survive
    assert code == 0, f"Cleanup failed: {stderr}"
    for protected_file in protected_files:
        assert protected_file.exists(), (
            f"CRITICAL: Protected file {protected_file.name} was removed!"
        )

    # Verify unprotected files were indeed removed
    assert not unprotected_orphan.exists(), "Unprotected orphan should be removed"
    assert not old_failed.exists(), "Old failed attempt should be removed"


@linux_only
def test_flock_prevents_concurrent_instances(tmp_path):
    """Test that flock prevents two supervisor instances from running simultaneously."""

    lock_file = tmp_path / "test.lock"

    # Background process 1: holds lock
    script1 = f"""
        set -euo pipefail
        exec 200>{lock_file}
        flock 200
        echo "LOCK_HELD" >&2
        sleep 10
    """

    # Start background process that acquires and holds lock
    proc1 = subprocess.Popen(
        ["bash", "-c", script1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(tmp_path),
    )

    # Give process 1 time to acquire lock
    time.sleep(0.5)

    # Process 2: try to acquire non-blocking lock (should fail)
    script2 = f"""
        set -euo pipefail
        exec 200>{lock_file}
        flock -n 200 && echo "ACQUIRED" || echo "BLOCKED"
    """

    try:
        result2 = subprocess.run(
            ["bash", "-c", script2], capture_output=True, text=True, cwd=str(tmp_path), timeout=2
        )

        # Process 2 should be blocked
        assert "BLOCKED" in result2.stdout, (
            f"Second instance should be blocked by lock. Got: {result2.stdout}"
        )
    finally:
        # Clean up background process
        proc1.terminate()
        try:
            proc1.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc1.kill()
            proc1.wait()


@linux_only
def test_backoff_calculation(tmp_path):
    """Test that exponential backoff calculation is correct."""

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Test backoff progression
    expected_backoffs = {
        1: 30,  # Initial: 30s
        2: 60,  # 2x: 60s
        3: 120,  # 4x: 120s
        4: 240,  # 8x: 240s
        5: 480,  # 16x: 480s
        # 15min ceiling kicks in around attempt 30
    }

    for attempt, expected_backoff in expected_backoffs.items():
        code, stdout, stderr = run_bash_function(
            str(supervisor_script), "calculate_backoff", attempt, tmp_dir=str(tmp_path)
        )

        assert code == 0, f"Backoff calculation failed: {stderr}"
        actual_backoff = int(stdout.strip())
        assert actual_backoff == expected_backoff, (
            f"Attempt {attempt}: expected {expected_backoff}s, got {actual_backoff}s"
        )

    # Test backoff ceiling at 15 minutes (900s)
    code, stdout, stderr = run_bash_function(
        str(supervisor_script),
        "calculate_backoff",
        50,  # High attempt number
        tmp_dir=str(tmp_path),
    )

    assert code == 0
    actual_backoff = int(stdout.strip())
    assert actual_backoff == 900, f"Backoff should be capped at 900s, got {actual_backoff}s"


@linux_only
def test_is_protected_function(tmp_path):
    """Test the is_protected() function correctly identifies protected paths."""

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Protected paths that should return 0 (is protected)
    protected_paths = [
        "storage/cookies.txt",
        "storage/changesets/",
        "storage/changesets/snapshot.json",
        "private_upload_state.abc123.json",
        "evidence_manifest.json",
        "ready_for_review.json",
        "publication_receipt.json",
        "source.info.json",
        "video.info.json",
    ]

    # Unprotected paths that should return 1 (not protected)
    unprotected_paths = [
        "video.part-Frag1",
        "video.mp4",
        "_failed_attempt_2026-11-03",
        "_broken_attempt_2026-11-03",
        "some_random_file.txt",
    ]

    for path in protected_paths:
        code, _, stderr = run_bash_function(
            str(supervisor_script), "is_protected", path, tmp_dir=str(tmp_path)
        )
        assert code == 0, (
            f"Path '{path}' should be protected but is_protected returned {code}: {stderr}"
        )

    for path in unprotected_paths:
        code, _, stderr = run_bash_function(
            str(supervisor_script), "is_protected", path, tmp_dir=str(tmp_path)
        )
        assert code == 1, f"Path '{path}' should NOT be protected but is_protected returned {code}"


@linux_only
def test_script_syntax():
    """Test that supervisor script has valid bash syntax."""

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    # Run bash syntax check
    result = subprocess.run(
        ["bash", "-n", str(supervisor_script)], capture_output=True, text=True, timeout=30
    )

    assert result.returncode == 0, f"Script has syntax errors: {result.stderr}"


@linux_only
def test_monitor_channel_live_script_syntax():
    """Test that monitor_channel_live.sh has valid bash syntax."""

    monitor_script = Path(__file__).parent.parent.parent / "scripts" / "monitor_channel_live.sh"
    assert monitor_script.is_file(), f"Required script not found: {monitor_script}"

    # Run bash syntax check
    result = subprocess.run(
        ["bash", "-n", str(monitor_script)], capture_output=True, text=True, timeout=30
    )

    assert result.returncode == 0, f"Script has syntax errors: {result.stderr}"


if __name__ == "__main__":
    # Allow running tests directly with pytest
    pytest.main([__file__, "-v"])


@linux_only
def test_nested_failed_attempt_removed(tmp_path):
    """Restos de captura ficam DENTRO do diretorio do video, nao na raiz.

    Regressao do mundo real: os 642 MB que entupiram o disco estavam em
    storage/live_capture/KP8Lk2P90Uc/_broken_attempt_2026-11-04/ -- profundidade
    2 a partir do CAPTURE_ROOT. A primeira versao usava `find -maxdepth 1` e
    limpava so o caso raso, deixando o maior intacto.
    """
    capture_root = tmp_path / "storage" / "live_capture"
    capture_root.mkdir(parents=True)
    old_time = time.time() - (3 * 24 * 3600)

    # profundidade 2: dentro do diretorio do video (o caso de 642 MB)
    video_dir = capture_root / "KP8Lk2P90Uc"
    video_dir.mkdir()
    nested_broken = video_dir / "_broken_attempt_2026-11-04"
    nested_broken.mkdir()
    (nested_broken / "source.f140.mp4.part").write_text("x" * 128)
    os.utime(nested_broken, (old_time, old_time))

    # profundidade 1: na raiz (o caso de 33 MB, que a versao antiga ja pegava)
    root_failed = capture_root / "sdkDoaqrDC4_failed_attempt_2026-11-03_2100"
    root_failed.mkdir()
    (root_failed / "frag.part").write_text("y" * 128)
    os.utime(root_failed, (old_time, old_time))

    # artefato legitimo no mesmo diretorio do video: NAO pode sumir junto
    keeper = video_dir / "source.info.json"
    keeper.write_text("{}")

    supervisor_script = (
        Path(__file__).parent.parent.parent / "scripts" / "live_monitor_supervisor.sh"
    )
    assert supervisor_script.is_file(), f"Required script not found: {supervisor_script}"

    code, stdout, stderr = run_bash_function(
        str(supervisor_script),
        "cleanup_artifacts",
        tmp_dir=str(tmp_path),
        env={"CAPTURE_ROOT": str(capture_root), "CLEANUP_FAILED_AFTER_DAYS": "2"},
    )

    assert code == 0, f"Cleanup failed: {stderr}"
    assert not nested_broken.exists(), "tentativa falha aninhada deveria ser removida"
    assert not root_failed.exists(), "tentativa falha na raiz deveria ser removida"
    assert video_dir.exists(), "o diretorio do video nao pode ser removido"
    assert keeper.exists(), "source.info.json e protegido e deve sobreviver"


@windows_only
@pytest.mark.parametrize("script_name", ["live_monitor_supervisor.sh", "monitor_channel_live.sh"])
def test_native_windows_capture_script_refuses_before_storage_changes(tmp_path, script_name):
    """Use actual Git for Windows Bash, never the WSL launcher or a fake shell."""
    git = shutil.which("git")
    assert git, "Git for Windows is required by the Windows CI job"
    git_bash = Path(git).resolve().parent.parent / "bin" / "bash.exe"
    if not git_bash.is_file():
        git_bash = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git/bin/bash.exe"
    assert git_bash.is_file(), "Git for Windows Bash was not found"
    kernel = subprocess.run(
        [str(git_bash), "-c", "uname -s"], capture_output=True, text=True, timeout=10, check=True
    )
    assert kernel.stdout.strip().startswith(("MINGW", "MSYS")), kernel.stdout
    script = Path(__file__).resolve().parents[2] / "scripts" / script_name
    assert script.is_file()
    capture = tmp_path / "storage" / "live_capture"
    capture.mkdir(parents=True)
    sentinel = capture / "source.info.json"
    sentinel.write_bytes(b"protected source evidence")
    orphan = capture / "video.part-Frag1"
    orphan.write_bytes(b"unreviewed native data")
    env = os.environ.copy()
    env.update(HOME=str(tmp_path), CAPTURE_ROOT=str(capture), REPO_ROOT=str(tmp_path))
    env.pop("LIVE_CHANNEL_URL", None)
    result = subprocess.run(
        [str(git_bash), script.as_posix()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert result.stderr.strip() == (
        "Live capture scripts require Linux/WSL; native Windows is unsupported"
    )
    assert sorted(path.name for path in capture.iterdir()) == [
        "source.info.json",
        "video.part-Frag1",
    ]
    assert sentinel.read_bytes() == b"protected source evidence"
    assert orphan.read_bytes() == b"unreviewed native data"
