"""
Tests for the cleanup module (T09 immediate cleanup).
"""

import pytest
from pathlib import Path

from src.application.services.retention.cleanup import (
    CleanupReport,
    sweep_run_directory,
)


class TestCleanupReport:
    """Tests for CleanupReport dataclass."""

    def test_cleanup_report_is_frozen(self):
        """CleanupReport should be frozen (immutable)."""
        report = CleanupReport(
            run_dir="/tmp/run",
            deleted_paths=("file1.txt",),
            preserved_paths=("file2.txt",),
            skipped_unclassified=(),
        )
        with pytest.raises(AttributeError):
            report.deleted_paths = ("other.txt",)


class TestSweepRunDirectory:
    """Tests for sweep_run_directory function."""

    def test_nonexistent_directory_raises_file_not_found(self):
        """Should raise FileNotFoundError if run_dir does not exist."""
        with pytest.raises(FileNotFoundError, match="does not exist"):
            sweep_run_directory("/nonexistent/path/12345")

    def test_dry_run_does_not_delete_files(self, tmp_path):
        """With dry_run=True, files should not be deleted but report should be accurate."""
        # Create test files
        durable_file = tmp_path / "test_pattern.txt"
        durable_file.write_text("durable content")

        transient_file = tmp_path / "test_cache.txt"
        transient_file.write_text("transient content")

        unknown_file = tmp_path / "test_unknown_xyz.txt"
        unknown_file.write_text("unknown content")

        # Run sweep with dry_run=True
        report = sweep_run_directory(tmp_path, dry_run=True)

        # Verify report structure
        assert isinstance(report, CleanupReport)
        assert report.run_dir == str(tmp_path)

        # All files should still exist on disk
        assert durable_file.exists()
        assert transient_file.exists()
        assert unknown_file.exists()

        # Report should correctly categorize files
        assert "test_pattern.txt" in report.preserved_paths
        assert "test_cache.txt" in report.deleted_paths
        assert "test_unknown_xyz.txt" in report.skipped_unclassified

    def test_actual_deletion_with_dry_run_false(self, tmp_path):
        """With dry_run=False, transient files should be deleted."""
        # Create test files
        durable_file = tmp_path / "test_pattern.txt"
        durable_file.write_text("durable content")

        transient_file = tmp_path / "test_cache.txt"
        transient_file.write_text("transient content")

        unknown_file = tmp_path / "test_unknown_xyz.txt"
        unknown_file.write_text("unknown content")

        # Run sweep with dry_run=False
        report = sweep_run_directory(tmp_path, dry_run=False)

        # TRANSIENT file should be deleted
        assert not transient_file.exists()

        # DURABLE and unknown files should still exist
        assert durable_file.exists()
        assert unknown_file.exists()

        # Report should be accurate
        assert "test_pattern.txt" in report.preserved_paths
        assert "test_cache.txt" in report.deleted_paths
        assert "test_unknown_xyz.txt" in report.skipped_unclassified

    def test_recursive_file_discovery(self, tmp_path):
        """Should recursively find and clean files in subdirectories."""
        # Create nested structure
        subdir = tmp_path / "subdir" / "nested"
        subdir.mkdir(parents=True)

        durable_file = subdir / "result_pattern.txt"
        durable_file.write_text("durable")

        transient_file = subdir / "temp_prompt.txt"
        transient_file.write_text("transient")

        # Run sweep
        report = sweep_run_directory(tmp_path, dry_run=False)

        # Transient should be deleted
        assert not transient_file.exists()

        # Durable should be preserved
        assert durable_file.exists()

        # Report should include relative paths
        assert any("result_pattern.txt" in path for path in report.preserved_paths)
        assert any("temp_prompt.txt" in path for path in report.deleted_paths)

    def test_empty_directory(self, tmp_path):
        """Should handle empty directory gracefully."""
        report = sweep_run_directory(tmp_path, dry_run=False)

        assert report.run_dir == str(tmp_path)
        assert len(report.deleted_paths) == 0
        assert len(report.preserved_paths) == 0
        assert len(report.skipped_unclassified) == 0

    def test_skips_directories_only_processes_files(self, tmp_path):
        """Should skip directories and only process files."""
        # Create directory (not a file)
        subdir = tmp_path / "test_pattern_dir"
        subdir.mkdir()

        # Create a file
        file_obj = tmp_path / "test_cache.txt"
        file_obj.write_text("content")

        report = sweep_run_directory(tmp_path, dry_run=False)

        # Directory should still exist (not deleted)
        assert subdir.exists()

        # File should be deleted (transient)
        assert not file_obj.exists()

        # Report should only mention the file
        assert "test_cache.txt" in report.deleted_paths
        assert not any("test_pattern_dir" in p for p in report.deleted_paths)

    def test_multiple_artifacts_in_report(self, tmp_path):
        """Report should contain all classified artifacts."""
        # Create various artifacts
        (tmp_path / "metric_001.txt").write_text("durable")
        (tmp_path / "cache_session.txt").write_text("transient")
        (tmp_path / "log_trace.txt").write_text("transient")
        (tmp_path / "pattern_approved.txt").write_text("durable")
        (tmp_path / "randomxyz123.txt").write_text("unknown")

        report = sweep_run_directory(tmp_path, dry_run=True)

        # Should have correct counts
        assert len(report.preserved_paths) == 2  # metric, pattern
        assert len(report.deleted_paths) == 2    # cache, log
        assert len(report.skipped_unclassified) == 1  # randomxyz123

    def test_report_paths_are_relative(self, tmp_path):
        """Report paths should be relative to run_dir, not absolute."""
        subdir = tmp_path / "deep" / "nested" / "path"
        subdir.mkdir(parents=True)

        file_obj = subdir / "data_metric.txt"
        file_obj.write_text("content")

        report = sweep_run_directory(tmp_path, dry_run=True)

        # Path should be relative, not absolute
        for path in report.preserved_paths:
            assert not path.startswith("/")
            assert "deep" in path
