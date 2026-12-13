"""Ordem permanente de melhoria contínua (spec 017, contrato em `origins.md`).

O dono autoriza, uma vez, um escopo com limites e validade (30 dias por padrão).
Enquanto a ordem vale, a rotina dispensa a frase do dono a cada escrita, mas
não dispensa nada mais: cada escrita ainda registra a própria ordem no
`OrderLedger` e passa pelo `PublicationGateway`. Este módulo é só lógica local:
ele guarda a ordem, detecta adulteração e aplica os limites antes de qualquer
escrita automática. Quem escreve no canal é o `PublicationGateway`.

Honest limit: como o `OrderLedger`, o SHA-256 detecta edição acidental ou
ingênua do arquivo, não uma assinatura criptográfica. Quem tem acesso de escrita
ao diretório de storage pode recalcular o hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.infrastructure import file_locks

SP_TZ = ZoneInfo("America/Sao_Paulo")

DEFAULT_LIMITS: dict[str, int] = {
    "metadata_videos_per_day": 3,
    "covers_per_day": 5,
    "title_changes_per_video": 1,
    "rest_days": 28,
    "min_video_age_days": 7,
    "vidiq_monthly_credits": 2000,
    "vidiq_daily_credits": 70,
}
DEFAULT_SCOPE: tuple[str, ...] = ("metadata", "title", "cover", "channel")
FORBIDDEN: tuple[str, ...] = (
    "visibility",
    "delete",
    "comments",
    "banner",
    "trailer",
    "sections",
    "reel_edit",
)
VALID_DAYS = 30
SHADOW_DAYS = 3

_ACTION_SCOPE: dict[str, str] = {
    "metadata": "metadata",
    "title": "title",
    "cover": "cover",
    "channel": "channel",
}
_VIDEO_ACTIONS = ("metadata", "title", "cover")
_METADATA_ACTIONS = ("metadata", "title")

Clock = Callable[[], datetime]


def _default_clock() -> datetime:
    return datetime.now(SP_TZ)


def _aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=SP_TZ)
    return moment


def _parse(text: str) -> datetime:
    return _aware(datetime.fromisoformat(text))


def _digest(record: Mapping[str, Any]) -> str:
    """SHA-256 canônico de todos os campos, exceto o próprio `sha256`."""
    body = {key: value for key, value in record.items() if key != "sha256"}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_scope(scope: Sequence[str]) -> list[str]:
    if isinstance(scope, str):
        raise ValueError("escopo deve ser uma lista de itens, não um texto")
    items: list[str] = []
    for item in scope:
        if item in FORBIDDEN:
            raise ValueError(f"escopo proibido pelo contrato: {item}")
        if item not in DEFAULT_SCOPE:
            raise ValueError(f"escopo fora do permitido: {item}")
        if item not in items:
            items.append(item)
    if not items:
        raise ValueError("escopo vazio")
    return items


def _merge_limits(limits: Mapping[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = dict(DEFAULT_LIMITS)
    merged.update(limits or {})
    for key, value in merged.items():
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"limite {key} deve ser inteiro positivo: {value!r}")
    return merged


def _validate_days(valid_days: int, shadow_days: int) -> None:
    if not isinstance(valid_days, int) or isinstance(valid_days, bool) or valid_days <= 0:
        raise ValueError("valid_days deve ser inteiro positivo")
    if not isinstance(shadow_days, int) or isinstance(shadow_days, bool):
        raise ValueError("shadow_days deve ser inteiro")
    if shadow_days < 0 or shadow_days > valid_days:
        raise ValueError("shadow_days deve ficar entre 0 e valid_days")


class StandingOrderStore:
    """Guarda a ordem permanente em `<base>/<id>.json` e o uso em `usage.jsonl`."""

    def __init__(self, base: Path | None = None, clock: Clock | None = None) -> None:
        if base is None:
            base = Path(os.getenv("STORAGE_PATH", "storage")) / "authority" / "standing"
        self.base = base
        self._clock: Clock = clock or _default_clock
        self.last_problem: str | None = None

    # ------------------------------------------------------------------ infra

    def _now(self, now: datetime | None = None) -> datetime:
        return _aware(now) if now is not None else _aware(self._clock())

    @property
    def _usage_path(self) -> Path:
        return self.base / "usage.jsonl"

    @contextmanager
    def _locked(self):
        self.base.mkdir(parents=True, exist_ok=True)
        lock_path = self.base / ".standing.lock"
        with open(lock_path, "a") as handle, file_locks.locked(handle):
            yield

    def _records(self) -> list[dict[str, Any]]:
        """Todas as ordens, da mais antiga para a mais recente. Arquivo ilegível levanta ValueError."""
        if not self.base.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for path in self.base.glob("*.json"):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError) as exc:
                raise ValueError(f"{path.name}: {exc}") from exc
        records.sort(key=lambda record: (record.get("seq", 0), str(record.get("id", ""))))
        return records

    def _latest(self) -> dict[str, Any] | None:
        records = self._records()
        return records[-1] if records else None

    def _seal_and_write(self, record: dict[str, Any]) -> None:
        record["sha256"] = _digest(record)
        self.base.mkdir(parents=True, exist_ok=True)
        path = self.base / f"{record['id']}.json"
        payload = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.base, delete=False
        ) as handle:
            handle.write(payload)
            temp = Path(handle.name)
        temp.replace(path)

    def _read_usage(self) -> list[dict[str, Any]]:
        if not self._usage_path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        lines = self._usage_path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict) or not isinstance(entry.get("action"), str):
                    raise ValueError("linha sem ação")
                _parse(entry["ts"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"linha {number} do usage.jsonl inválida") from exc
            entries.append(entry)
        return entries

    # ------------------------------------------------------------- ordem

    def authorize(
        self,
        *,
        scope: Sequence[str] = DEFAULT_SCOPE,
        limits: Mapping[str, Any] | None = None,
        valid_days: int = VALID_DAYS,
        shadow_days: int = SHADOW_DAYS,
        created_by: str = "owner",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Grava uma ordem nova e aposenta a anterior. Recusa escopo proibido e limites inválidos."""
        moment = self._now(now)
        scope_items = _validate_scope(scope)
        merged = _merge_limits(limits)
        _validate_days(valid_days, shadow_days)
        with self._locked():
            previous = self._latest()
            record: dict[str, Any] = {
                "id": uuid.uuid4().hex[:12],
                "seq": (previous.get("seq", 0) if previous else 0) + 1,
                "scope": scope_items,
                "limits": merged,
                "created_at": moment.isoformat(),
                "valid_until": (moment + timedelta(days=valid_days)).isoformat(),
                "shadow_until": (moment + timedelta(days=shadow_days)).isoformat(),
                "paused": False,
                "created_by": created_by,
            }
            self._seal_and_write(record)
            if (
                previous is not None
                and not previous.get("superseded_by")
                and previous.get("sha256") == _digest(previous)
            ):
                previous["superseded_by"] = record["id"]
                self._seal_and_write(previous)
            return record

    def active(self, now: datetime | None = None) -> dict[str, Any] | None:
        """A ordem mais recente, se estiver íntegra, não pausada, não vencida e não substituída."""
        self.last_problem = None
        moment = self._now(now)
        try:
            latest = self._latest()
        except ValueError as exc:
            self.last_problem = f"ordem ilegível: {exc}"
            return None
        if latest is None:
            self.last_problem = "nenhuma ordem permanente autorizada"
            return None
        if latest.get("sha256") != _digest(latest):
            self.last_problem = "adulteração: o SHA-256 da ordem não confere"
            return None
        if latest.get("superseded_by"):
            self.last_problem = "ordem substituída por outra"
            return None
        if latest.get("paused"):
            self.last_problem = "ordem pausada"
            return None
        if moment >= _parse(latest["valid_until"]):
            self.last_problem = "ordem vencida"
            return None
        return latest

    def pause(self, reason: str = "", now: datetime | None = None) -> dict[str, Any] | None:
        """Desliga a ordem na hora. Não reescreve uma ordem adulterada."""
        moment = self._now(now)
        with self._locked():
            latest = self._latest()
            if latest is None:
                return None
            if latest.get("sha256") != _digest(latest):
                raise ValueError(
                    "ordem adulterada: não dá para pausar pelo arquivo; autorize de novo"
                )
            if latest.get("paused"):
                return latest
            latest["paused"] = True
            latest["paused_at"] = moment.isoformat()
            latest["pause_reason"] = str(reason)
            self._seal_and_write(latest)
            return latest

    def resume(self, now: datetime | None = None) -> dict[str, Any]:
        """Retoma a ordem pausada, desde que ela ainda esteja íntegra, vigente e não substituída."""
        moment = self._now(now)
        with self._locked():
            latest = self._latest()
            if latest is None:
                raise ValueError("nenhuma ordem permanente para retomar")
            if latest.get("sha256") != _digest(latest):
                raise ValueError("ordem adulterada: autorize de novo")
            if latest.get("superseded_by"):
                raise ValueError("ordem substituída: autorize de novo")
            if moment >= _parse(latest["valid_until"]):
                raise ValueError("ordem vencida: autorize de novo")
            if not latest.get("paused"):
                return latest
            latest["paused"] = False
            latest["resumed_at"] = moment.isoformat()
            self._seal_and_write(latest)
            return latest

    def is_shadow(self, now: datetime | None = None) -> bool:
        """True enquanto a ordem ativa estiver nos primeiros dias (prepara e relata, não aplica)."""
        moment = self._now(now)
        order = self.active(moment)
        if order is None:
            return False
        return moment < _parse(order["shadow_until"])

    # ------------------------------------------------------------- limites

    def check(
        self,
        action: str,
        *,
        video_id: str | None = None,
        video_age_days: int | None = None,
        in_studio_experiment: bool = False,
        now: datetime | None = None,
    ) -> tuple[bool, str]:
        """Diz se a ação automática pode rodar agora, com o motivo em português."""
        moment = self._now(now)
        order = self.active(moment)
        if order is None:
            return False, f"sem ordem permanente ativa ({self.last_problem})"
        if action not in _ACTION_SCOPE:
            return False, f"ação desconhecida: {action}"
        if _ACTION_SCOPE[action] not in order["scope"]:
            return False, f"ação fora do escopo autorizado: {action}"
        if self.is_shadow(moment):
            return False, "modo sombra: prepara e relata, não aplica"

        limits: dict[str, Any] = order["limits"]
        if action in _VIDEO_ACTIONS:
            if not video_id:
                return False, "vídeo não informado"
            if video_age_days is None:
                return False, "idade desconhecida: o vídeo não é tocado"
            if video_age_days < limits["min_video_age_days"]:
                return False, (
                    f"vídeo com {video_age_days} dia(s); o mínimo é "
                    f"{limits['min_video_age_days']} dias"
                )
            if in_studio_experiment:
                return False, "vídeo em teste do Studio (Testar e comparar): não é tocado"

        try:
            usage = self._read_usage()
        except ValueError as exc:
            return False, f"log de uso ilegível: {exc}"

        if action in _VIDEO_ACTIONS:
            touches = [_parse(entry["ts"]) for entry in usage if entry.get("video_id") == video_id]
            if touches:
                days_since = (moment - max(touches)).days
                if moment - max(touches) < timedelta(days=limits["rest_days"]):
                    return False, (
                        f"vídeo mudou há {days_since} dia(s); descanso de "
                        f"{limits['rest_days']} dias"
                    )

        if action == "title":
            done = sum(
                1
                for entry in usage
                if entry["action"] == "title" and entry.get("video_id") == video_id
            )
            if done >= limits["title_changes_per_video"]:
                return False, (
                    f"título já trocado {done} vez(es) neste vídeo; "
                    f"o máximo é {limits['title_changes_per_video']}"
                )

        today = moment.astimezone(SP_TZ).date()
        today_entries = [
            entry for entry in usage if _parse(entry["ts"]).astimezone(SP_TZ).date() == today
        ]
        if action in _METADATA_ACTIONS:
            videos = {
                entry["video_id"]
                for entry in today_entries
                if entry["action"] in _METADATA_ACTIONS and entry.get("video_id")
            }
            cap = limits["metadata_videos_per_day"]
            if video_id not in videos and len(videos) >= cap:
                return False, f"teto diário de metadados atingido ({cap} vídeos)"

        if action == "cover":
            videos = {
                entry["video_id"]
                for entry in today_entries
                if entry["action"] == "cover" and entry.get("video_id")
            }
            cap = limits["covers_per_day"]
            if video_id not in videos and len(videos) >= cap:
                return False, f"teto diário de capas atingido ({cap} por dia)"

        if action == "channel" and any(entry["action"] == "channel" for entry in today_entries):
            return False, "canal: já houve uma alteração hoje (máximo 1 por dia)"

        return True, "ok"

    def record_use(
        self, action: str, *, video_id: str | None = None, now: datetime | None = None
    ) -> None:
        """Acrescenta uma linha em `usage.jsonl` com trava de arquivo."""
        if action not in _ACTION_SCOPE:
            raise ValueError(f"ação desconhecida: {action}")
        moment = self._now(now)
        line = json.dumps(
            {"ts": moment.isoformat(), "action": action, "video_id": video_id},
            ensure_ascii=False,
        )
        self.base.mkdir(parents=True, exist_ok=True)
        with open(self._usage_path, "a", encoding="utf-8") as handle, file_locks.locked(handle):
            handle.write(line + "\n")
            handle.flush()

    def usage_today(self, now: datetime | None = None) -> dict[str, Any]:
        """Contagens do dia (America/Sao_Paulo): vídeos com metadados, capas e canal."""
        moment = self._now(now)
        today = moment.astimezone(SP_TZ).date()
        entries = [
            entry
            for entry in self._read_usage()
            if _parse(entry["ts"]).astimezone(SP_TZ).date() == today
        ]
        return {
            "date": today.isoformat(),
            "metadata_videos": len(
                {
                    entry["video_id"]
                    for entry in entries
                    if entry["action"] in _METADATA_ACTIONS and entry.get("video_id")
                }
            ),
            "covers": len(
                {
                    entry["video_id"]
                    for entry in entries
                    if entry["action"] == "cover" and entry.get("video_id")
                }
            ),
            "channel": sum(1 for entry in entries if entry["action"] == "channel"),
        }


__all__ = [
    "DEFAULT_LIMITS",
    "DEFAULT_SCOPE",
    "FORBIDDEN",
    "SHADOW_DAYS",
    "StandingOrderStore",
    "VALID_DAYS",
]
