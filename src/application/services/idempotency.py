from __future__ import annotations

import hashlib
import json
from typing import Any


def stable_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_idempotency_key(
    run_id: str,
    operation: str,
    target: str,
    payload: Any | None = None,
) -> str:
    data = {
        "run_id": run_id,
        "operation": operation,
        "target": target,
        "payload": payload,
    }
    return stable_hash(data)
