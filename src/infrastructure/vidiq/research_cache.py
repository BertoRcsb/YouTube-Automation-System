from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


class VidIQResearchCache:
    """Deterministic file cache keyed by tool plus exact validated arguments."""

    def __init__(self, storage_path: str | None = None, ttl_hours: float | None = None):
        base = storage_path or os.getenv("STORAGE_PATH") or "./storage"
        self.directory = Path(base) / "vidiq_cache" / "research"
        self.ttl_hours = (
            ttl_hours
            if ttl_hours is not None
            else float(os.getenv("VIDIQ_RESEARCH_CACHE_TTL_HOURS", "24"))
        )

    def get(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        path = self._path(tool, arguments)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text())
            cached_at = datetime.fromisoformat(payload["cached_at"])
            if cached_at.tzinfo is None:
                cached_at = cached_at.replace(tzinfo=UTC)
            if datetime.now(UTC) - cached_at > timedelta(hours=self.ttl_hours):
                return None
            result = payload.get("result")
            return result if isinstance(result, dict) else None
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    def put(self, tool: str, arguments: dict[str, Any], result: dict[str, Any]) -> None:
        path = self._path(tool, arguments)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "tool": tool,
            "arguments": arguments,
            "cached_at": datetime.now(UTC).isoformat(),
            "result": result,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))

    def _path(self, tool: str, arguments: dict[str, Any]) -> Path:
        canonical = json.dumps(
            {"tool": tool, "arguments": arguments},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        signature = hashlib.sha256(canonical.encode()).hexdigest()
        return self.directory / tool.replace("/", "_") / f"{signature}.json"
