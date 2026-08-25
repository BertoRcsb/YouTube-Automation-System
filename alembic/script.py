"""Minimal Alembic ScriptDirectory compatibility used by tests."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .config import Config


def _normalize_down_revision(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(item) for item in value if item is not None}
    return {str(value)}


@dataclass(frozen=True)
class _RevisionFile:
    revision: str
    down_revisions: set[str]


class ScriptDirectory:
    """Very small subset of :class:`alembic.script.ScriptDirectory`."""

    def __init__(self, location: str | Path) -> None:
        self.location = Path(location)

    @classmethod
    def from_config(cls, config: Config) -> ScriptDirectory:
        location = config.get_main_option("script_location", "alembic")
        return cls(location)

    def _version_files(self) -> Iterable[Path]:
        versions = self.location / "versions"
        if not versions.exists():
            return []
        return sorted(
            path for path in versions.iterdir() if path.suffix == ".py" and path.is_file()
        )

    def _load_revision_files(self) -> list[_RevisionFile]:
        revisions: list[_RevisionFile] = []
        for path in self._version_files():
            spec = importlib.util.spec_from_file_location(f"alembic_revision_{path.stem}", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            revision = getattr(module, "revision", None)
            if revision is None:
                continue
            revisions.append(
                _RevisionFile(
                    revision=str(revision),
                    down_revisions=_normalize_down_revision(getattr(module, "down_revision", None)),
                )
            )
        return revisions

    def get_heads(self) -> list[str]:
        revisions = self._load_revision_files()
        if not revisions:
            return []

        all_revisions = {item.revision for item in revisions}
        referenced = {down for item in revisions for down in item.down_revisions if down in all_revisions}
        return sorted(all_revisions - referenced)
