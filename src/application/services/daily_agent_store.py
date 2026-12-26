"""Persist daily advisory reservations and validated responses across CLI runs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.application.services.daily_session_store import SAO_PAULO, file_lock, read_json, write_json


class DailyAdvisoryStore:
    """Claim each provider request atomically before it can incur cost.

    Budget can be a finite number (cents) or float('inf') for unlimited.
    Daily spending is tracked and visible in receipts for auditing.
    """

    def __init__(self, root: Path, *, budget_cents: int | float):
        self.path = root / ".daily-advisory.json"
        self.lock = root / ".daily-advisory.lock"
        self.budget_cents = budget_cents

    def _load(self) -> dict:
        if self.path.exists():
            return read_json(self.path)
        return {"attempts": {}, "cache": {}}

    def claim(
        self, key: str, *, provider: str, model: str, cents: int, lease_seconds: float
    ) -> tuple[str, Any]:
        with file_lock(self.lock):
            state = self._load()
            if key in state["cache"]:
                return "cached", state["cache"][key]
            now = datetime.now(SAO_PAULO)
            day = now.date().isoformat()
            attempts = state["attempts"].setdefault(day, {})
            matching = [receipt for receipt in attempts.values() if receipt["input_sha256"] == key]
            for receipt in matching:
                if receipt.get("finished"):
                    return "prior_attempt", receipt["finished"]
            if any(receipt["expires_at_epoch"] > now.timestamp() for receipt in matching):
                return "pending", None
            # Only enforce budget if it's finite (not unlimited).
            if (
                self.budget_cents != float("inf")
                and sum(receipt["reserved_cents"] for receipt in attempts.values()) + cents
                > self.budget_cents
            ):
                return "budget_exhausted", None
            # A request that began just before midnight remains in flight after rollover.
            if any(
                entry["input_sha256"] == key
                and not entry.get("finished")
                and entry["expires_at_epoch"] > now.timestamp()
                for other_day, entries in state["attempts"].items()
                if other_day != day
                for entry in entries.values()
            ):
                return "pending", None
            claim_id = uuid4().hex
            attempts[claim_id] = {
                "provider": provider,
                "requested_model": model,
                "input_sha256": key,
                "reserved_cents": cents,
                "reserved_at": now.isoformat(),
                "expires_at_epoch": now.timestamp() + lease_seconds,
            }
            write_json(self.path, state)
            return "reserved", (day, claim_id)

    def finish(
        self,
        key: str,
        claim: tuple[str, str],
        *,
        detail: dict,
        analysis: dict | None,
    ) -> None:
        with file_lock(self.lock):
            state = self._load()
            day, claim_id = claim
            state["attempts"][day][claim_id]["finished"] = detail
            if analysis is not None:
                state["cache"][key] = {"analysis": analysis, "detail": detail}
            write_json(self.path, state)
