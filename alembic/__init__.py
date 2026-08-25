"""Local Alembic compatibility layer.

This repository keeps migration scripts under the ``alembic/`` directory, so
the package name shadows the external Alembic distribution when the repo is on
``sys.path``.  The project only needs a very small subset of Alembic's public
surface for tests and migration loading, so we provide a deterministic
compatibility layer here.
"""

from . import context, op
from .config import Config
from .script import ScriptDirectory

__all__ = [
    "Config",
    "ScriptDirectory",
    "context",
    "op",
]
