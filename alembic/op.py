"""Minimal Alembic op compatibility used by migration scripts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class _OperationLog:
    calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = field(default_factory=list)

    def record(self, name: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append((name, args, kwargs))


_operations = _OperationLog()


def create_table(*args: Any, **kwargs: Any) -> None:
    _operations.record("create_table", *args, **kwargs)


def drop_table(*args: Any, **kwargs: Any) -> None:
    _operations.record("drop_table", *args, **kwargs)


def alter_column(*args: Any, **kwargs: Any) -> None:
    _operations.record("alter_column", *args, **kwargs)


def get_operations() -> list[tuple[str, tuple[Any, ...], dict[str, Any]]]:
    return list(_operations.calls)
