"""Repositório de padrões aprendidos pelo sistema (spec 017, T4.3).

Os padrões ficam em config/knowledge/learned_patterns.yaml e são lidos pela geração
de títulos, descrições, tags, capas, Shorts e Reels.

Regras de escrita:
- cada mutação pega trava (file_locks) num arquivo .lock ao lado, recarrega o YAML do disco
  e só então grava, para não sobrescrever alteração feita por outro processo;
- a gravação é atômica (arquivo temporário + os.replace);
- YAML inválido levanta LearnedPatternsError e o arquivo não é tocado.

Limitação: comentários dentro da lista `patterns` não sobrevivem a uma gravação.
Só o cabeçalho de comentários do topo do arquivo é preservado.
"""

import copy
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from src.infrastructure import file_locks

DEFAULT_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "knowledge" / "learned_patterns.yaml"
)
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
KINDS = frozenset(
    {
        "title",
        "description",
        "tags",
        "cover",
        "short_edit",
        "reel_caption",
        "reel_hashtags",
        "posting_time",
    }
)
STATUSES = frozenset({"baseline", "candidate", "rejected"})
SCOPE_KEYS = ("game", "format", "platform")
_SCHEMA_VERSION = 1


class LearnedPatternsError(Exception):
    """Arquivo de padrões com YAML inválido ou estrutura incoerente."""


@dataclass(frozen=True)
class Pattern:
    id: str
    kind: str
    scope: dict
    rule: dict
    evidence: dict
    status: str
    promoted_at: str | None
    updated_at: str | None


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"kind inválido: {kind!r}. Valores aceitos: {sorted(KINDS)}")


def _check_reason(reason: str) -> None:
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("o motivo (reason) é obrigatório")


def _validate_entry(entry: object, seen: set[str]) -> None:
    if not isinstance(entry, dict):
        raise LearnedPatternsError("item de `patterns` não é um mapa")
    pattern_id = entry.get("id")
    if not isinstance(pattern_id, str) or not pattern_id.strip():
        raise LearnedPatternsError("item sem `id` válido")
    if pattern_id in seen:
        raise LearnedPatternsError(f"id duplicado no arquivo: {pattern_id!r}")
    seen.add(pattern_id)
    if entry.get("kind") not in KINDS:
        raise LearnedPatternsError(f"kind inválido em {pattern_id!r}: {entry.get('kind')!r}")
    if entry.get("status") not in STATUSES:
        raise LearnedPatternsError(f"status inválido em {pattern_id!r}: {entry.get('status')!r}")
    for key in ("scope", "rule", "evidence"):
        value = entry.get(key)
        if value is not None and not isinstance(value, dict):
            raise LearnedPatternsError(f"`{key}` de {pattern_id!r} deve ser um mapa")


def _to_pattern(entry: dict) -> Pattern:
    return Pattern(
        id=entry["id"],
        kind=entry["kind"],
        scope=copy.deepcopy(entry.get("scope") or {}),
        rule=copy.deepcopy(entry.get("rule") or {}),
        evidence=copy.deepcopy(entry.get("evidence") or {}),
        status=entry["status"],
        promoted_at=entry.get("promoted_at"),
        updated_at=entry.get("updated_at"),
    )


def _find(entries: list[dict], pattern_id: str) -> dict:
    for entry in entries:
        if entry["id"] == pattern_id:
            return entry
    raise ValueError(f"padrão não encontrado: {pattern_id!r}")


def _header_of(text: str) -> str:
    """Devolve as linhas iniciais de comentário/vazias, para repô-las ao gravar."""
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            kept.append(line)
        else:
            break
    return "".join(kept)


class LearnedPatterns:
    """Leitura e mutação dos padrões aprendidos. Cada chamada lê o arquivo do disco."""

    def __init__(self, path: Path | None = None, clock: Callable[[], datetime] | None = None):
        self.path = Path(path) if path is not None else DEFAULT_PATH
        self._clock = clock or (lambda: datetime.now(SAO_PAULO))
        self._lock_path = self.path.with_name(self.path.name + ".lock")

    # ----- leitura -------------------------------------------------------

    def all(self) -> list[Pattern]:
        _, entries = self._read()
        return [_to_pattern(entry) for entry in entries]

    def active(
        self,
        kind: str,
        *,
        game: str | None = None,
        format: str | None = None,  # noqa: A002 - nome pedido na spec
        platform: str | None = None,
    ) -> list[Pattern]:
        """Padrões em uso (baseline) do kind que valem para o escopo informado.

        Um argumento None não filtra. Chave de scope ausente no padrão vale para qualquer valor.
        """
        wanted = {"game": game, "format": format, "platform": platform}
        result: list[Pattern] = []
        for pattern in self.all():
            if pattern.kind != kind or pattern.status != "baseline":
                continue
            matches = all(
                wanted[key] is None or key not in pattern.scope or pattern.scope[key] == wanted[key]
                for key in SCOPE_KEYS
            )
            if matches:
                result.append(pattern)
        return result

    # ----- mutações ------------------------------------------------------

    def add_candidate(
        self,
        pattern_id: str,
        kind: str,
        scope: dict,
        rule: dict,
        evidence: dict,
    ) -> Pattern:
        if not isinstance(pattern_id, str) or not pattern_id.strip():
            raise ValueError("pattern_id é obrigatório")
        _check_kind(kind)
        with self._locked():
            header, entries = self._read()
            if any(entry["id"] == pattern_id for entry in entries):
                raise ValueError(f"id já existe: {pattern_id!r}")
            entry = {
                "id": pattern_id,
                "kind": kind,
                "scope": copy.deepcopy(scope),
                "rule": copy.deepcopy(rule),
                "evidence": copy.deepcopy(evidence),
                "status": "candidate",
                "promoted_at": None,
                "updated_at": self._now(),
            }
            entries.append(entry)
            self._write(header, entries)
        return _to_pattern(entry)

    def promote(self, pattern_id: str, evidence: dict | None = None) -> Pattern:
        """candidate -> baseline. Campos de `evidence` informados são somados aos existentes."""
        with self._locked():
            header, entries = self._read()
            entry = _find(entries, pattern_id)
            if entry["status"] != "candidate":
                raise ValueError(
                    f"só candidate pode ser promovido; {pattern_id!r} está em {entry['status']!r}"
                )
            now = self._now()
            entry["status"] = "baseline"
            entry["promoted_at"] = now
            entry["updated_at"] = now
            if evidence:
                merged = dict(entry.get("evidence") or {})
                merged.update(copy.deepcopy(evidence))
                entry["evidence"] = merged
            self._write(header, entries)
        return _to_pattern(entry)

    def reject(self, pattern_id: str, reason: str) -> Pattern:
        """candidate ou baseline -> rejected. O motivo vai para evidence['rejected_reason']."""
        _check_reason(reason)
        with self._locked():
            header, entries = self._read()
            entry = _find(entries, pattern_id)
            if entry["status"] not in ("candidate", "baseline"):
                raise ValueError(
                    f"{pattern_id!r} já está em {entry['status']!r}; não pode ser rejeitado"
                )
            entry["status"] = "rejected"
            entry["updated_at"] = self._now()
            evidence = dict(entry.get("evidence") or {})
            evidence["rejected_reason"] = reason
            entry["evidence"] = evidence
            self._write(header, entries)
        return _to_pattern(entry)

    def demote(self, pattern_id: str, reason: str) -> Pattern:
        """baseline -> candidate. Zera promoted_at e grava o motivo em evidence['demoted_reason']."""
        _check_reason(reason)
        with self._locked():
            header, entries = self._read()
            entry = _find(entries, pattern_id)
            if entry["status"] != "baseline":
                raise ValueError(
                    f"só baseline pode ser rebaixado; {pattern_id!r} está em {entry['status']!r}"
                )
            entry["status"] = "candidate"
            entry["promoted_at"] = None
            entry["updated_at"] = self._now()
            evidence = dict(entry.get("evidence") or {})
            evidence["demoted_reason"] = reason
            entry["evidence"] = evidence
            self._write(header, entries)
        return _to_pattern(entry)

    # ----- internos ------------------------------------------------------

    def _now(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with (
            open(self._lock_path, "a", encoding="utf-8") as lock_file,
            file_locks.locked(lock_file),
        ):
            yield

    def _read(self) -> tuple[str, list[dict]]:
        """Devolve (cabeçalho de comentários, lista crua de padrões). Ausente = vazio."""
        if not self.path.exists():
            return "", []
        text = self.path.read_text(encoding="utf-8")
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise LearnedPatternsError(f"YAML inválido em {self.path}: {exc}") from exc
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise LearnedPatternsError(f"raiz de {self.path} deve ser um mapa")
        if data.get("version", _SCHEMA_VERSION) != _SCHEMA_VERSION:
            raise LearnedPatternsError(f"versão de esquema não suportada em {self.path}")
        patterns = data.get("patterns") or []
        if not isinstance(patterns, list):
            raise LearnedPatternsError("`patterns` deve ser uma lista")
        seen: set[str] = set()
        for entry in patterns:
            _validate_entry(entry, seen)
        return _header_of(text), patterns

    def _write(self, header: str, entries: list[dict]) -> None:
        body = yaml.safe_dump(
            {"version": _SCHEMA_VERSION, "patterns": entries},
            sort_keys=False,
            allow_unicode=True,
        )
        text = header + body
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
