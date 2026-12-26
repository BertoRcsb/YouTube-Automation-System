from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class LocalRunStore:
    """Small file-backed store for single-machine MAX dry-runs."""

    def __init__(self, root: str | Path = ".youtube-automation/runs") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, run_id: str, payload: dict[str, Any]) -> Path:
        path = self.root / f"{run_id}.json"
        document = {**payload, "saved_at": datetime.now(UTC).isoformat()}
        path.write_text(json.dumps(document, indent=2, ensure_ascii=False, default=str))
        return path

    def load(self, run_id: str) -> dict[str, Any]:
        path = self.root / f"{run_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"local run not found: {run_id}")
        document = json.loads(path.read_text())
        if not isinstance(document, dict):
            raise ValueError(f"local run must contain a JSON object: {run_id}")
        return document

    def approve(self, run_id: str, approved_by: str) -> Path:
        """Persist an explicit human approval for a local release."""
        run = self.load(run_id)
        if run.get("status") != "READY_FOR_REVIEW":
            raise ValueError("local run is not READY_FOR_REVIEW")
        release_id = run.get("release_id")
        if not release_id:
            raise ValueError("local run has no immutable release_id")
        binding = {
            "run_id": run_id,
            "release_id": release_id,
            "spec_hash": run.get("spec_hash"),
            "release_manifest_path": run.get("release_manifest_path"),
            "release_artifacts": run.get("release_artifacts", {}),
        }
        binding_hash = hashlib.sha256(
            json.dumps(binding, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        path = self.root / f"{run_id}.approval.json"
        path.write_text(
            json.dumps(
                {
                    **binding,
                    "binding_hash": binding_hash,
                    "approved_by": approved_by,
                    "approved_at": datetime.now(UTC).isoformat(),
                    "status": "APPROVED",
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return path

    def approval(self, run_id: str) -> dict[str, Any] | None:
        path = self.root / f"{run_id}.approval.json"
        if not path.exists():
            return None
        document = json.loads(path.read_text())
        if not isinstance(document, dict):
            raise ValueError(f"local approval must contain a JSON object: {run_id}")
        return document
