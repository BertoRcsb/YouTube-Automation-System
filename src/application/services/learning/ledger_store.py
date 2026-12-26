"""Persistent JSON storage for learning ledgers with promotion decision recording."""

import contextlib
import json
import math
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .ledgers import LEDGER_NAMES, PromotionDecision, evaluate_promotion

if TYPE_CHECKING:
    pass


def ledger_path(name: str, *, base_dir: Path | str | None = None) -> Path:
    """
    Validate ledger name and return its file path.

    Args:
        name: Ledger name (must be in LEDGER_NAMES).
        base_dir: Optional base directory. If None, uses STORAGE_PATH env var or './storage'.

    Returns:
        Path to the ledger JSON file.

    Raises:
        ValueError: If name is not in LEDGER_NAMES.
    """
    if name not in LEDGER_NAMES:
        raise ValueError(f"Invalid ledger name '{name}'. Must be one of {LEDGER_NAMES}")

    if base_dir is None:
        storage_path = os.getenv("STORAGE_PATH", "./storage")
        return Path(storage_path) / "learning" / f"{name}.json"
    return Path(base_dir) / f"{name}.json"


def load_ledger(name: str, *, base_dir: Path | str | None = None) -> dict:
    """
    Load a ledger from disk.

    Args:
        name: Ledger name.
        base_dir: Optional base directory.

    Returns:
        Dictionary contents of the ledger, or empty dict if file doesn't exist.
    """
    path = ledger_path(name, base_dir=base_dir)
    if not path.exists():
        return {}

    with open(path, encoding="utf-8") as f:
        document = json.load(f)
    if not isinstance(document, dict):
        raise ValueError(f"learning ledger must contain a JSON object: {name}")
    return document


def save_ledger(name: str, data: dict, *, base_dir: Path | str | None = None) -> Path:
    """
    Save a ledger to disk.

    Args:
        name: Ledger name.
        data: Dictionary to save.
        base_dir: Optional base directory.

    Returns:
        Path where the ledger was written.
    """
    return write_json_atomic(ledger_path(name, base_dir=base_dir), data)


def write_json_atomic(path: Path, data: dict) -> Path:
    """Write a durable JSON replacement for ledgers and session records."""
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
        # Make the rename durable across a machine crash where the platform
        # supports syncing directory entries.
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
        except OSError:
            directory_fd = None
        if directory_fd is not None:
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise

    return path


def ensure_all_ledgers_exist(*, base_dir: Path | str | None = None) -> tuple[Path, ...]:
    """
    Ensure all 6 ledgers exist on disk.

    Creates empty ledgers if they don't exist. Does not overwrite existing ledgers.

    Args:
        base_dir: Optional base directory.

    Returns:
        Tuple of Paths for all 6 ledgers (existing and newly created).
    """
    paths = []
    for name in LEDGER_NAMES:
        path = ledger_path(name, base_dir=base_dir)
        if not path.exists():
            save_ledger(name, {}, base_dir=base_dir)
        paths.append(path)

    return tuple(paths)


def record_candidate_result(
    name: str,
    key: str,
    candidate_metric: float | None,
    *,
    base_dir: Path | str | None = None,
    min_improvement: float = 0.10,
    max_regression: float = 0.05,
) -> PromotionDecision:
    """
    Record a candidate metric and make a promotion decision.

    Loads the ledger, compares candidate to baseline, and either promotes
    (updating the ledger) or rejects (leaving the ledger unchanged).

    Args:
        name: Ledger name.
        key: Key in the ledger (e.g., a video ID or content identifier).
        candidate_metric: New metric value to consider for promotion.
        base_dir: Optional base directory.
        min_improvement: Minimum improvement threshold (default 10%).
        max_regression: Maximum allowed regression (default 5%).

    Returns:
        PromotionDecision with promoted status and reason.
    """
    ledger_data = load_ledger(name, base_dir=base_dir)

    # Extract baseline metric from ledger
    baseline = ledger_data.get(key, {}).get("metric") if key in ledger_data else None

    # Evaluate promotion decision
    decision = evaluate_promotion(
        baseline, candidate_metric, min_improvement=min_improvement, max_regression=max_regression
    )

    # If promoted, update the ledger
    if decision.promoted:
        ledger_data[key] = {"metric": candidate_metric, "promoted_from": baseline}
        save_ledger(name, ledger_data, base_dir=base_dir)

    return decision


def record_observation(
    name: str,
    key: str,
    *,
    value: float | int | None,
    source: str,
    evidence_id: str,
    observed_at: str | datetime | None = None,
    dimensions: dict | None = None,
    base_dir: Path | str | None = None,
) -> bool:
    """Append an idempotent, provenance-bearing observation; unavailable stays null."""
    if not key.strip() or not source.strip() or not evidence_id.strip():
        raise ValueError("key, source, and evidence_id are required")
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or (isinstance(value, float) and not math.isfinite(value))
    ):
        raise ValueError("value must be a finite number or None")
    ledger = load_ledger(name, base_dir=base_dir)
    record = ledger.setdefault(key, {"observations": []})
    observations = record.setdefault("observations", [])
    if any(item.get("evidence_id") == evidence_id for item in observations):
        return False
    timestamp = observed_at or datetime.now(UTC)
    if isinstance(timestamp, datetime):
        if timestamp.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        timestamp = timestamp.isoformat()
    observations.append(
        {
            "value": value,
            "source": source,
            "evidence_id": evidence_id,
            "observed_at": timestamp,
            "dimensions": dimensions or {},
        }
    )
    save_ledger(name, ledger, base_dir=base_dir)
    return True
