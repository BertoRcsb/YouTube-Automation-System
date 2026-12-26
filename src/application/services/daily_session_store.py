"""Durable daily-session state alongside the legacy live session manifests."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.application.services.learning.ledger_store import write_json_atomic as write_json

logger = logging.getLogger(__name__)

SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
TERMINAL_STATES = {"PUBLISHED", "CLEANED"}
FAILURE_STATES = {"FAILED_RECOVERABLE", "FAILED_BLOCKING"}
NEXT_STATES = {
    "IDLE": ["PREPARING", "LIVE_FINISHED"],
    "PREPARING": ["PREPARED", "LIVE_FINISHED"],
    "PREPARED": ["PREPARING", "LIVE_ACTIVE", "LIVE_FINISHED"],
    "LIVE_ACTIVE": ["LIVE_FINISHED"],
    "LIVE_FINISHED": ["POST_PROCESSING"],
    "POST_PROCESSING": ["PUBLISHED"],
    # Owner-ordered reopening (`--reabrir`, spec 003) for derivatives added later.
    "PUBLISHED": ["CLEANED", "POST_PROCESSING"],
    "CLEANED": ["POST_PROCESSING"],
}


class DailySessionError(ValueError):
    pass


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise DailySessionError(f"Documento JSON inválido: {path.name}.")
    return payload


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    from src.infrastructure.file_locks import locked

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle, locked(handle):
        yield


@dataclass(frozen=True)
class DailySessionStore:
    root: Path
    channel_id: str

    def directory(self, session_id: str) -> Path:
        if not SESSION_ID.fullmatch(session_id):
            raise DailySessionError("ID de sessão inválido.")
        directory = self.root / session_id
        if directory.is_symlink() or directory.resolve().parent != self.root.resolve():
            raise DailySessionError("Diretório da sessão fora do armazenamento autorizado.")
        return directory

    def load(self, session_id: str) -> dict:
        path = self.directory(session_id) / "daily.json"
        if not path.is_file():
            raise DailySessionError(f"Sessão diária ausente: {session_id}.")
        state = read_json(path)
        if state["session_id"] != session_id or state["channel_id"] != self.channel_id:
            raise DailySessionError("Sessão e canal não correspondem.")
        return self._normalize(state)

    def save(self, state: dict) -> None:
        if state["channel_id"] != self.channel_id:
            raise DailySessionError("Canal da sessão diferente do canal autorizado.")
        write_json(self.directory(state["session_id"]) / "daily.json", self._normalize(state))

    @staticmethod
    def _normalize(state: dict) -> dict:
        if "phase" not in state:
            if state.get("cleaned_at"):
                phase = "CLEANED"
            elif state.get("ended_at"):
                phase = "POST_PROCESSING" if state.get("formats") else "LIVE_FINISHED"
            elif state.get("live_result", {}).get("status") == "VERIFIED":
                phase = "LIVE_ACTIVE"
            else:
                phase = "PREPARED" if state.get("live_package") else "IDLE"
            state["phase"] = phase
        state["version"] = 2
        state["run_id"] = state["session_id"]
        state.setdefault("steps", [])
        state.setdefault("temporary_artifacts", [])
        state.setdefault("status", state["phase"])
        state["next_states"] = NEXT_STATES[state["phase"]]
        return state

    def record(
        self,
        state: dict,
        command: str,
        phase: str,
        *,
        result: dict | None = None,
        inputs: dict | None = None,
        error: str | None = None,
    ) -> None:
        previous = state["phase"]
        if phase != previous and phase not in NEXT_STATES[previous]:
            raise DailySessionError(f"Transição diária inválida: {previous} → {phase}.")
        if error and error not in FAILURE_STATES:
            raise DailySessionError("Estado de falha diário inválido.")
        previous_status = state["status"]
        state["phase"] = phase
        state["status"] = error or phase
        previous_report = state.get("last_step", {})
        attempt = (
            previous_report.get("attempt", 1) + 1
            if (previous_report.get("command") == command and previous_report.get("error"))
            else 1
        )
        report = {
            "run_id": state["run_id"],
            "command": command,
            "previous_state": previous_status,
            "state": state["status"],
            "phase": phase,
            "at": datetime.now(UTC).isoformat(),
            "attempt": attempt,
            "inputs": inputs or {},
            "result": result or {},
            "error": error,
            "next_states": NEXT_STATES[phase],
        }
        state["last_step"] = report
        state["steps"].append(report)
        self.save(state)

    def register_temporary(self, state: dict, path: Path) -> None:
        directory = self.directory(state["session_id"])
        if path.is_relative_to(directory) and not path.is_symlink():
            relative = str(path.relative_to(directory))
            if relative not in state["temporary_artifacts"]:
                state["temporary_artifacts"].append(relative)

    def lock(self, session_id: str):
        return file_lock(self.directory(session_id) / ".daily.lock")

    def all(self) -> list[dict]:
        states = [read_json(path) for path in sorted(self.root.glob("*/daily.json"))]
        return [
            self._normalize(state) for state in states if state["channel_id"] == self.channel_id
        ]

    def set_next_context(self, updates: dict) -> dict:
        with file_lock(self.root / ".daily-create.lock"):
            path = self.root / ".daily-next-context.json"
            available = read_json(path) if path.is_file() else {}
            previous = available.get(self.channel_id, {})
            consumed = previous and any(
                state.get("context_order_at") == previous["issued_at"] for state in self.all()
            )
            context = {} if consumed else dict(previous.get("context", {}))
            if updates.get("map_pending"):
                context.update(map=None, hook=None, reset=False)
            if updates.get("campaign_pending"):
                context.update(campaign=None, hook=None)
            context.update({key: value for key, value in updates.items() if value is not None})
            available[self.channel_id] = {
                "context": context,
                "issued_at": datetime.now(UTC).isoformat(),
            }
            write_json(path, available)
            return {"status": "CONTEXTO_DA_PRÓXIMA_LIVE", "context": context}

    def session_id_from_state(self, state: dict) -> str:
        session_id = state.get("session_id")
        if not isinstance(session_id, str):
            raise DailySessionError("ID de sessão inválido.")
        self.directory(session_id)
        return session_id

    def select(self, session_id: str | None, *, purpose: str) -> str:
        if session_id:
            self.load(session_id)
            return session_id
        states = self.all()
        if purpose == "finish":

            def created_at(state: dict) -> datetime | None:
                try:
                    value = datetime.fromisoformat(str(state["created_at"]).replace("Z", "+00:00"))
                except (KeyError, ValueError):
                    return None
                return value if value.tzinfo else value.replace(tzinfo=UTC)

            eligible = [
                state
                for state in states
                if not state.get("ended_at")
                or (
                    state.get("status") == "FAILED_RECOVERABLE"
                    and state.get("phase") == "LIVE_FINISHED"
                )
            ]
            if eligible:
                selected = max(
                    eligible,
                    key=lambda state: created_at(state) or datetime.min.replace(tzinfo=UTC),
                )
                created = created_at(selected)
                if created is not None:
                    age_seconds = (datetime.now(UTC) - created).total_seconds()
                    if age_seconds > 3 * 86400:
                        raise DailySessionError(
                            "A sessão mais recente aberta é de "
                            f"{int(age_seconds // 86400)} dias atrás ({selected['session_id']}); "
                            "informe --session-id da live que acabou."
                        )
                return self.session_id_from_state(selected)
        if purpose in {"prepare", "activate", "finish", "context"}:
            eligible = [state for state in states if not state.get("ended_at")]
            current = [
                state
                for state in eligible
                if state["date"] == datetime.now(SAO_PAULO).date().isoformat()
            ]
            eligible = current or eligible
        elif purpose == "publish":
            eligible = [
                state
                for state in states
                if state.get("ended_at")
                and any(
                    row.get("result", {}).get("status")
                    not in {"VERIFIED", "PUBLISHED", "SCHEDULED"}
                    for row in state["candidates"].values()
                )
            ]
        elif purpose == "media":
            eligible = [
                state
                for state in states
                if state.get("ended_at") and state["phase"] not in TERMINAL_STATES
            ]
        elif purpose == "status":
            eligible = [state for state in states if not state.get("ended_at")] or states
        else:
            eligible = states
        if not eligible and purpose in {"publish", "finish", "media"}:
            eligible = [state for state in states if state.get("ended_at")]
            if eligible:
                eligible = [max(eligible, key=lambda state: state["created_at"])]
        if not eligible:
            raise DailySessionError(
                "Nenhuma sessão elegível. Use `preparar a live` para abrir uma sessão."
            )
        if len(eligible) > 1:
            # Pick the most recent session automatically instead of blocking
            selected = max(eligible, key=lambda state: state["created_at"])
            skipped = [s["session_id"] for s in eligible if s != selected]
            logger.info(
                "Multiple eligible sessions; selected %s, skipped: %s",
                selected["session_id"],
                skipped,
            )
            return self.session_id_from_state(selected)
        return self.session_id_from_state(eligible[0])

    def prepare_id(self, session_id: str | None, *, game: str | None, platform: str | None) -> str:
        with file_lock(self.root / ".daily-create.lock"):
            states = self.all()
            today = datetime.now(SAO_PAULO).date().isoformat()
            open_states = [
                state for state in states if not state.get("ended_at") and state["date"] == today
            ]
            if session_id and any(state["session_id"] == session_id for state in states):
                state = self.load(session_id)
                if state.get("ended_at") or state["date"] != today:
                    raise DailySessionError(
                        "A sessão informada não é uma preparação aberta de hoje."
                    )
                return session_id
            if not session_id and open_states:
                if len(open_states) != 1:
                    raise DailySessionError(
                        "Há mais de uma sessão aberta hoje. Informe --session-id."
                    )
                return self.session_id_from_state(open_states[0])
            if not session_id:
                sequence = 1
                while self.directory(f"{today}-{sequence}").exists():
                    sequence += 1
                session_id = f"{today}-{sequence}"
            if (self.directory(session_id) / "daily.json").exists():
                raise DailySessionError("Este identificador já pertence a outra sessão.")
            game = game or "Arma Reforger"
            matching = [
                state for state in states if state["context"]["game"].casefold() == game.casefold()
            ]
            previous = max(matching, key=lambda state: state["created_at"], default=None)
            previous_context = previous["context"] if previous else {}
            context = {
                "game": game,
                "platform": platform or _profile_platform(),
                **{
                    field: previous_context.get(field)
                    for field in ("map", "map_pending", "server", "campaign", "campaign_pending")
                },
            }
            pending_path = self.root / ".daily-next-context.json"
            available = read_json(pending_path) if pending_path.is_file() else {}
            pending = available.get(self.channel_id, {})
            pending_id = pending.get("issued_at") if game.casefold() == "arma reforger" else None
            if pending_id and not any(
                state.get("context_order_at") == pending_id for state in states
            ):
                context.update(pending["context"])
            self.save(
                {
                    "version": 2,
                    "phase": "IDLE",
                    "session_id": session_id,
                    "channel_id": self.channel_id,
                    "date": today,
                    "created_at": datetime.now(UTC).isoformat(),
                    "context": context,
                    "context_order_at": pending_id,
                    "candidates": {},
                    "formats": {},
                    "sources": [],
                    "references": [],
                }
            )
            return session_id


def _profile_platform() -> str:
    from src.application.services.channel_profile import load_channel_profile

    return load_channel_profile().platform
