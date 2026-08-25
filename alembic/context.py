"""Minimal Alembic context compatibility used by env.py."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from .config import Config


@dataclass
class _ContextState:
    config: Config = field(default_factory=Config)
    offline_mode: bool = False
    configure_kwargs: dict[str, Any] = field(default_factory=dict)


_state = _ContextState()

config = _state.config


def is_offline_mode() -> bool:
    return _state.offline_mode


def configure(**kwargs: Any) -> None:
    _state.configure_kwargs = dict(kwargs)


@contextmanager
def begin_transaction():
    yield


def run_migrations() -> None:
    return None

