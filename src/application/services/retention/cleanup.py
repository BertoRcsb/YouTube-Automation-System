"""
Cleanup module for removing transient artifacts from run directories.

Implements immediate cleanup (T09) using the artifact classifier to identify
and remove only transient files, while preserving durable artifacts.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from src.application.services.retention.artifact_classifier import (
    UnclassifiedArtifactError,
    classify_artifact,
)


@dataclass(frozen=True)
class CleanupReport:
    """Report of cleanup operation on a run directory."""

    run_dir: str
    deleted_paths: tuple[str, ...]
    preserved_paths: tuple[str, ...]
    skipped_unclassified: tuple[str, ...]


def sweep_run_directory(
    run_dir: str | Path, *, dry_run: bool = False
) -> CleanupReport:
    """
    Sweep a run directory and remove transient artifacts.

    Args:
        run_dir: Path to the run directory to clean.
        dry_run: If True, report what would be deleted without actually deleting.

    Returns:
        CleanupReport: Summary of deleted, preserved, and skipped artifacts.

    Raises:
        FileNotFoundError: If run_dir does not exist.
    """
    run_dir_path = Path(run_dir)

    if not run_dir_path.exists():
        raise FileNotFoundError(f"Run directory does not exist: {run_dir}")

    deleted: list[str] = []
    preserved: list[str] = []
    skipped: list[str] = []

    # Iterate all files recursively in run_dir
    for file_path in run_dir_path.rglob("*"):
        # Skip directories
        if file_path.is_dir():
            continue

        # Get relative path for reporting
        relative_path = str(file_path.relative_to(run_dir_path))

        # Use file stem (name without extension) as logical_name
        logical_name = file_path.stem

        try:
            # Pass only the filename to avoid directory structure affecting classification
            classification = classify_artifact(
                logical_name=logical_name, path=file_path.name
            )

            if classification == "TRANSIENT":
                deleted.append(relative_path)
                if not dry_run:
                    file_path.unlink()
            elif classification == "DURABLE":
                preserved.append(relative_path)

        except UnclassifiedArtifactError:
            skipped.append(relative_path)

    return CleanupReport(
        run_dir=str(run_dir_path),
        deleted_paths=tuple(sorted(deleted)),
        preserved_paths=tuple(sorted(preserved)),
        skipped_unclassified=tuple(sorted(skipped)),
    )
