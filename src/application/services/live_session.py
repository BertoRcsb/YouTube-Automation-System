"""Durable, local state machine for a live preparation session.

The session manifest is the hand-off point between natural-language commands and
the deterministic publishing/capture services.  It never performs a remote
write; callers must explicitly invoke the existing publication gateway after
the ``live ativa`` authorization has been persisted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class SessionError(ValueError):
    """Raised when a live-session command violates its state contract."""


class SessionState(StrEnum):
    PREPARED = "PREPARED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    LIVE_DETECTED = "LIVE_DETECTED"
    CLAIMED = "CLAIMED"
    APPLIED = "APPLIED"
    VERIFIED = "VERIFIED"
    CAPTURING = "CAPTURING"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    OWNER_CONFIRMED = "OWNER_CONFIRMED"
    CONSOLIDATED = "CONSOLIDATED"
    CLEANED = "CLEANED"


_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_TERMINAL = {SessionState.CLEANED}


@dataclass(frozen=True)
class LiveSessionManifest:
    session_id: str
    channel_id: str
    game: str
    created_at: str
    state: SessionState = SessionState.PREPARED
    package_sha256: str | None = None
    live_id: str | None = None
    owner_order_hash: str | None = None
    owner_success_ack: str | None = None
    permanent_ledgers: tuple[str, ...] = ()
    temporary_roots: tuple[str, ...] = ()
    events: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if not _SESSION_ID.fullmatch(self.session_id):
            raise SessionError("session_id must be a safe path component")
        if not self.channel_id.strip():
            raise SessionError("channel_id is required")
        if not self.game.strip():
            raise SessionError("game is required")
        if self.package_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", self.package_sha256
        ):
            raise SessionError("package_sha256 must be a SHA-256 hex digest")

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "channel_id": self.channel_id,
            "game": self.game,
            "created_at": self.created_at,
            "state": self.state.value,
            "package_sha256": self.package_sha256,
            "live_id": self.live_id,
            "owner_order_hash": self.owner_order_hash,
            "owner_success_ack": self.owner_success_ack,
            "permanent_ledgers": list(self.permanent_ledgers),
            "temporary_roots": list(self.temporary_roots),
            "events": [dict(event) for event in self.events],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LiveSessionManifest:
        return cls(
            session_id=str(raw["session_id"]),
            channel_id=str(raw["channel_id"]),
            game=str(raw["game"]),
            created_at=str(raw["created_at"]),
            state=SessionState(str(raw.get("state", SessionState.PREPARED))),
            package_sha256=raw.get("package_sha256"),
            live_id=raw.get("live_id"),
            owner_order_hash=raw.get("owner_order_hash"),
            owner_success_ack=raw.get("owner_success_ack"),
            permanent_ledgers=tuple(str(item) for item in raw.get("permanent_ledgers", ())),
            temporary_roots=tuple(str(item) for item in raw.get("temporary_roots", ())),
            events=tuple(dict(item) for item in raw.get("events", ())),
        )


_ALLOWED: dict[SessionState, frozenset[SessionState]] = {
    SessionState.PREPARED: frozenset({SessionState.READY_FOR_REVIEW}),
    SessionState.READY_FOR_REVIEW: frozenset({SessionState.LIVE_DETECTED}),
    SessionState.LIVE_DETECTED: frozenset({SessionState.CLAIMED, SessionState.CAPTURING}),
    SessionState.CLAIMED: frozenset({SessionState.APPLIED}),
    SessionState.APPLIED: frozenset({SessionState.VERIFIED}),
    SessionState.VERIFIED: frozenset({SessionState.CAPTURING, SessionState.PUBLISHING}),
    SessionState.CAPTURING: frozenset({SessionState.PUBLISHING}),
    SessionState.PUBLISHING: frozenset({SessionState.PUBLISHED}),
    SessionState.PUBLISHED: frozenset({SessionState.OWNER_CONFIRMED}),
    SessionState.OWNER_CONFIRMED: frozenset({SessionState.CONSOLIDATED}),
    SessionState.CONSOLIDATED: frozenset({SessionState.CLEANED}),
    SessionState.CLEANED: frozenset(),
}


@dataclass
class LiveSessionStore:
    root: Path = field(
        default_factory=lambda: Path(os.getenv("STORAGE_PATH", "storage")) / "live_sessions"
    )

    def _path(self, session_id: str) -> Path:
        if not _SESSION_ID.fullmatch(session_id):
            raise SessionError("invalid session_id")
        return self.root / session_id / "manifest.json"

    def create(self, *, session_id: str, channel_id: str, game: str) -> LiveSessionManifest:
        path = self._path(session_id)
        if path.exists():
            raise SessionError(f"session already exists: {session_id}")
        manifest = LiveSessionManifest(
            session_id=session_id,
            channel_id=channel_id,
            game=game,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._write(manifest)
        return manifest

    def load(self, session_id: str) -> LiveSessionManifest:
        path = self._path(session_id)
        if not path.is_file():
            raise FileNotFoundError(path)
        return LiveSessionManifest.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def transition(
        self, session_id: str, target: SessionState, **updates: Any
    ) -> LiveSessionManifest:
        current = self.load(session_id)
        if target not in _ALLOWED[current.state]:
            raise SessionError(f"invalid transition {current.state.value} -> {target.value}")
        event = {
            "at": datetime.now(UTC).isoformat(),
            "from": current.state.value,
            "to": target.value,
        }
        events = (*current.events, event)
        manifest = LiveSessionManifest(
            **{**current.to_dict(), **updates, "state": target, "events": events}
        )
        self._write(manifest)
        return manifest

    def acknowledge_success(self, session_id: str, message: str) -> LiveSessionManifest:
        current = self.load(session_id)
        if current.state != SessionState.PUBLISHED:
            raise SessionError("success acknowledgement requires PUBLISHED state")
        if not message.strip():
            raise SessionError("success message is required")
        return self.transition(
            session_id, SessionState.OWNER_CONFIRMED, owner_success_ack=_hash(message)
        )

    def _write(self, manifest: LiveSessionManifest) -> None:
        path = self._path(manifest.session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(manifest.to_dict(), sort_keys=True, indent=2, ensure_ascii=False)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            handle.write(payload)
            temporary = Path(handle.name)
        temporary.replace(path)


def _hash(value: str) -> str:
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


__all__ = ["LiveSessionManifest", "LiveSessionStore", "SessionError", "SessionState"]
