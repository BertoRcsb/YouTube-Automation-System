"""Local owner priority windows; never an editorial approval or publishing action.

Callers must authenticate the owner and confirm exact YouTube live identity and
actualStartTime/actualEndTime using a trusted platform readback. Preparation
only arms a session; it cannot substitute for a confirmed start.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.application.services.daily_session_store import SESSION_ID, VIDEO_ID, file_lock, read_json
from src.application.services.learning.ledger_store import write_json_atomic

CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
MAX_MINUTES = 120
FORMATS = ("shorts", "cortes", "gameplay")
NUMBER_WORDS = {
    "um": 1,
    "dois": 2,
    "tres": 3,
    "quatro": 4,
    "cinco": 5,
    "seis": 6,
    "sete": 7,
    "oito": 8,
    "nove": 9,
    "dez": 10,
    "onze": 11,
    "doze": 12,
    "treze": 13,
    "catorze": 14,
    "quatorze": 14,
    "quinze": 15,
    "vinte": 20,
    "trinta": 30,
    "sessenta": 60,
}
COMMAND = re.compile(
    r"(?:os )?ultimos? (?P<n>[0-9]{1,3}|[a-z]+) minutos?"
    r"(?: (?:foram |foi |estao |esta |ficaram )?(?:muito )?(?:bons?|otimos?|excelentes?|legais?))?"
    r"(?: (?:para|pra|pro|pros) (?P<target>shorts?|cortes?|gameplays?|todos|tudo))?"
)


@dataclass(frozen=True)
class PriorityIntent:
    minutes: int
    formats: tuple[str, ...]


def parse_priority_command(text: str) -> PriorityIntent | None:
    """Recognize only complete, explicit minute commands, never quotations."""
    normalized = "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )
    normalized = " ".join(normalized.strip().rstrip(".!").split())
    match = COMMAND.fullmatch(normalized)
    if not match:
        return None
    number = match["n"]
    minutes = int(number) if number.isdigit() else NUMBER_WORDS.get(number, 0)
    if not 1 <= minutes <= MAX_MINUTES:
        raise ValueError(f"Intervalo deve ter entre 1 e {MAX_MINUTES} minutos.")
    targets = {
        "short": "shorts",
        "shorts": "shorts",
        "corte": "cortes",
        "cortes": "cortes",
        "gameplay": "gameplay",
        "gameplays": "gameplay",
    }
    target = targets.get(match["target"])
    return PriorityIntent(minutes, (target,) if target else FORMATS)


def _instant(value: str | datetime) -> datetime:
    timestamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
        raise ValueError("Timestamp confiavel com fuso horario obrigatorio.")
    return timestamp.astimezone(UTC)


def _stamp(value: str | datetime) -> str:
    return _instant(value).isoformat()


def _validate_id(pattern: re.Pattern, value: str) -> None:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("Identificador invalido.")


class LivePriorityMarkers:
    """A lock-protected local ledger per canonical channel, with isolated live records."""

    def __init__(self, root: Path | str, channel_id: str):
        _validate_id(CHANNEL_ID, channel_id)
        self.root = Path(root).resolve()
        self.channel_id = channel_id
        self.directory = self.root / "live_priority_markers"
        self.path = self.directory / f"{channel_id}.json"
        self.lock_path = self.directory / f"{channel_id}.lock"

    def _check_paths(self) -> None:
        if self.directory.is_symlink() or self.directory.resolve().parent != self.root:
            raise ValueError("Diretorio de marcadores fora do armazenamento autorizado.")
        if any(
            p.is_symlink() or p.resolve().parent != self.directory.resolve()
            for p in (self.path, self.lock_path)
        ):
            raise ValueError("Arquivo de marcadores fora do armazenamento autorizado.")

    def _load(self) -> dict:
        self._check_paths()
        if not self.path.exists():
            return {
                "version": 1,
                "channel_id": self.channel_id,
                "armed_session": None,
                "active_live": None,
                "lives": {},
            }
        state = read_json(self.path)
        if (
            state.get("version") != 1
            or state.get("channel_id") != self.channel_id
            or not isinstance(state.get("lives"), dict)
        ):
            raise ValueError("Ledger de marcadores invalido.")
        return state

    def _save(self, state: dict) -> None:
        self._check_paths()
        write_json_atomic(self.path, state)

    def arm(self, session_id: str) -> None:
        """Prepare for the next confirmed live; do not start a clock."""
        _validate_id(SESSION_ID, session_id)
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            matches = [row for row in state["lives"].values() if row["session_id"] == session_id]
            if matches:
                if len(matches) == 1 and not matches[0]["actual_end_utc"]:
                    return  # Safe retry of preparation for the already-confirmed live.
                raise ValueError("Sessao ja vinculada; prepare uma nova sessao para outra live.")
            active = state["active_live"]
            if (
                active
                and not state["lives"][active].get("actual_end_utc")
                and state["lives"][active]["session_id"] != session_id
            ):
                raise ValueError("Live anterior ainda nao encerrada com evidencia.")
            state["armed_session"] = session_id
            self._save(state)

    def confirm_start(
        self,
        session_id: str,
        live_id: str,
        actual_start_utc: str | datetime,
        *,
        observed_at: str | datetime | None = None,
    ) -> dict:
        _validate_id(SESSION_ID, session_id)
        _validate_id(VIDEO_ID, live_id)
        start = _instant(actual_start_utc)
        observed = _instant(observed_at) if observed_at is not None else datetime.now(UTC)
        if start > observed:
            raise ValueError("Inicio real nao pode estar no futuro.")
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            prior = state["lives"].get(live_id)
            if prior is not None:
                if (
                    not isinstance(prior, dict)
                    or prior.get("session_id") != session_id
                    or prior["actual_start_utc"] != _stamp(start)
                ):
                    raise ValueError("Identidade ou inicio da live diverge da evidencia anterior.")
                return prior
            if any(row["session_id"] == session_id for row in state["lives"].values()):
                raise ValueError("Sessao ja vinculada a outra live.")
            if state["armed_session"] != session_id:
                raise ValueError("Sessao nao armada.")
            active = state["active_live"]
            if active:
                end = state["lives"][active].get("actual_end_utc")
                if not end or start < _instant(end):
                    raise ValueError("Nova live cruza live anterior nao reconciliada.")
            row: dict[str, Any] = {
                "live_id": live_id,
                "session_id": session_id,
                "actual_start_utc": _stamp(start),
                "actual_end_utc": None,
                "markers": {},
            }
            state["lives"][live_id] = row
            state["active_live"] = live_id
            self._save(state)
            return row

    @staticmethod
    def _live(state: dict, session_id: str, live_id: str) -> dict:
        _validate_id(SESSION_ID, session_id)
        _validate_id(VIDEO_ID, live_id)
        row = state["lives"].get(live_id)
        if (
            not isinstance(row, dict)
            or row.get("session_id") != session_id
            or row.get("live_id") != live_id
        ):
            raise ValueError("Live/sessao exata nao confirmada.")
        return row

    def confirm_end(
        self,
        session_id: str,
        live_id: str,
        actual_end_utc: str | datetime,
        *,
        observed_at: str | datetime | None = None,
    ) -> dict:
        end = _instant(actual_end_utc)
        observed = _instant(observed_at) if observed_at is not None else datetime.now(UTC)
        if end > observed:
            raise ValueError("Fim real nao pode estar no futuro.")
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            row = self._live(state, session_id, live_id)
            if end <= _instant(row["actual_start_utc"]):
                raise ValueError("Fim anterior/igual ao inicio.")
            if row["actual_end_utc"] and row["actual_end_utc"] != _stamp(end):
                raise ValueError("Fim real diverge da evidencia anterior.")
            row["actual_end_utc"] = _stamp(end)
            self._save(state)
            return row

    def mark(
        self,
        session_id: str,
        live_id: str,
        text: str,
        occurred_at: str | datetime,
        *,
        event_id: str | None = None,
        observed_at: str | datetime | None = None,
    ) -> dict:
        """Record an exact event time, not the time an agent processed the command."""
        intent = parse_priority_command(text)
        if not intent:
            raise ValueError("Comando de marcacao nao reconhecido.")
        occurred = _instant(occurred_at)
        observed = _instant(observed_at) if observed_at is not None else datetime.now(UTC)
        if occurred > observed:
            raise ValueError("Ocorrencia do comando no futuro.")
        if event_id is not None and (
            not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 512
        ):
            raise ValueError("ID de evento invalido.")
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            row = self._live(state, session_id, live_id)
            # An immutable event ID survives retries; absent an ID use exact UTC,
            # numeric interval and target set. Conflicting retries fail closed.
            event_key = (
                event_id
                if event_id is not None
                else (f"{_stamp(occurred)}:{intent.minutes}:{','.join(intent.formats)}")
            )
            marker_id = hashlib.sha256(
                f"{self.channel_id}:{live_id}:{'event' if event_id else 'timestamp'}:{event_key}".encode()
            ).hexdigest()
            marker = {
                "marker_id": marker_id,
                "occurred_at_utc": _stamp(occurred),
                "minutes": intent.minutes,
                "formats": list(intent.formats),
                "priority": "OWNER_DISCOVERY_ONLY",
            }
            prior = row["markers"].get(marker_id)
            if prior is not None:
                if prior != marker:
                    raise ValueError("Evento repetido com conteudo divergente.")
                window = self._window(row, prior)
                if window is None:
                    raise ValueError("Comando sem intersecao com live confirmada.")
                return window
            if state["active_live"] != live_id:
                raise ValueError("Comando para live anterior; nao reatribuir.")
            window = self._window(row, marker)
            if window is None:
                raise ValueError("Comando sem intersecao com live confirmada.")
            row["markers"][marker_id] = marker
            self._save(state)
            return window

    @staticmethod
    def _window(row: dict, marker: dict) -> dict | None:
        live_start = _instant(row["actual_start_utc"])
        occurred = _instant(marker["occurred_at_utc"])
        start = max(live_start, occurred - timedelta(minutes=marker["minutes"]))
        end = min(occurred, _instant(row["actual_end_utc"])) if row["actual_end_utc"] else occurred
        if end <= start:
            return None
        return {
            **marker,
            "session_id": row["session_id"],
            "live_id": row["live_id"],
            "start_utc": _stamp(start),
            "end_utc": _stamp(end),
            "start_seconds": (start - live_start).total_seconds(),
            "end_seconds": (end - live_start).total_seconds(),
        }

    def clock(self, session_id: str, live_id: str, at: str | datetime) -> dict:
        """Global live elapsed time plus auxiliary elapsed since latest prior mark."""
        stamp = _instant(at)
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            row = self._live(state, session_id, live_id)
            start = _instant(row["actual_start_utc"])
            end = _instant(row["actual_end_utc"]) if row["actual_end_utc"] else stamp
            instant = min(stamp, end)
            if instant < start:
                raise ValueError("Relogio antes do inicio confirmado.")
            previous = [
                _instant(m["occurred_at_utc"])
                for m in row["markers"].values()
                if start < _instant(m["occurred_at_utc"]) <= instant
            ]
            latest = max(previous, default=start)
            return {
                "live_elapsed_seconds": (instant - start).total_seconds(),
                "since_last_marker_seconds": (instant - latest).total_seconds(),
            }

    def windows(self, session_id: str, live_id: str, format: str | None = None) -> list[dict]:  # noqa: A002 - preserve public keyword
        """Ordered owner hints; consumers still must verify narrative and technical gates."""
        if format is not None and format not in FORMATS:
            raise ValueError("Formato invalido.")
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            row = self._live(state, session_id, live_id)
            windows = [
                self._window(row, marker)
                for marker in row["markers"].values()
                if format is None or format in marker["formats"]
            ]
            return sorted(
                (w for w in windows if w is not None),
                key=lambda w: (w["start_seconds"], w["end_seconds"], w["marker_id"]),
            )

    def binding(self, session_id: str) -> dict:
        """Report only the exact armed/confirmed session, with no guessed live."""
        _validate_id(SESSION_ID, session_id)
        self._check_paths()
        with file_lock(self.lock_path):
            state = self._load()
            matches = [row for row in state["lives"].values() if row["session_id"] == session_id]
            if len(matches) > 1:
                raise ValueError("Mais de uma live vinculada a sessao.")
            if matches:
                return {k: v for k, v in matches[0].items() if k != "markers"}
            return {"session_id": session_id, "armed": state["armed_session"] == session_id}


def windows_for_source(root: Path, state: dict, source: dict, format: str) -> list[dict]:  # noqa: A002 - preserve public keyword
    """Use offsets only for a verified, untrimmed own-channel VOD timeline."""
    try:
        live_id = state["live_id"]
        proof = state["priority_vod_identity"]
        channel_id = state["channel_id"]
        session_id = state["session_id"]
        _validate_id(VIDEO_ID, live_id)
        _validate_id(SESSION_ID, session_id)
        _validate_id(CHANNEL_ID, channel_id)
        if (
            proof["live_id"] != live_id
            or proof["sha256"] != source["sha256"]
            or proof["channel_id"] != channel_id
            or proof["receipt_schema"] != 1
            or proof["origin"] != "own_channel_vod"
            or not re.fullmatch(r"[a-f0-9]{64}", source["sha256"])
        ):
            return []
        # Persisted identity alone (especially from a previous release) is not
        # provenance. Revalidate the exact session file and acquisition receipt.
        from src.application.services.daily_vod import read_vod_receipt

        exact = (
            Path(root).resolve() / "live_sessions" / session_id / "source" / f"live-{live_id}.mp4"
        )
        if (
            exact.is_symlink()
            or exact.resolve() != exact
            or Path(source["path"]).resolve() != exact
        ):
            return []
        receipt = read_vod_receipt(exact, live_id, channel_id)
        if not receipt or receipt["sha256"] != source["sha256"]:
            return []
        ledger = LivePriorityMarkers(root, channel_id)
        binding = ledger.binding(state["session_id"])
        if binding.get("live_id") != live_id or not binding.get("actual_end_utc"):
            return []
        duration = float(source["duration_seconds"])
        elapsed = (
            _instant(binding["actual_end_utc"]) - _instant(binding["actual_start_utc"])
        ).total_seconds()
        if not duration > 0 or abs(duration - elapsed) > 2.0:
            return []
        target = "cortes" if format == "cuts" else format
        return [
            row
            for row in ledger.windows(state["session_id"], live_id, target)
            if row["end_seconds"] <= duration
        ]
    except (KeyError, TypeError, ValueError, OSError, RuntimeError):
        return []


def intersects_priority(start: float, end: float, windows: list[dict]) -> bool:
    """A discovery hint, never authorization or evidence of an event."""
    return any(start < row["end_seconds"] and end >= row["start_seconds"] for row in windows)
