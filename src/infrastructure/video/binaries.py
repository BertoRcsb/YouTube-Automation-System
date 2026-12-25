"""Resolve explicitly configured, system, or project-local media binaries."""

import os
import shutil
from pathlib import Path


def media_binary(name: str) -> str:
    configured = os.getenv(f"{name.upper()}_BINARY")
    if configured:
        return configured
    if shutil.which(name):
        return name
    local = Path(__file__).resolve().parents[3] / "storage" / "tools" / "ffmpeg" / name
    return str(local) if local.is_file() else name
