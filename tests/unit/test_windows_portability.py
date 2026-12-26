"""Spec 016: the daily core runs on native Windows (no fcntl, no getuid)."""

from __future__ import annotations

import ast
import subprocess
import sys
import threading
import time
from pathlib import Path

from src.infrastructure import file_locks

SRC = Path(__file__).resolve().parents[2] / "src"


def test_no_module_imports_fcntl_outside_the_lock_helper():
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name == "file_locks.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if "fcntl" in names:
                offenders.append(str(path.relative_to(SRC)))
    assert offenders == []


def test_lock_is_exclusive_between_threads(tmp_path):
    lock_path = tmp_path / "x.lock"
    order: list[str] = []

    def worker(name: str) -> None:
        with lock_path.open("a") as handle, file_locks.locked(handle):
            order.append(f"{name}-in")
            time.sleep(0.05)
            order.append(f"{name}-out")

    threads = [threading.Thread(target=worker, args=(str(i),)) for i in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    pairs = [order[i : i + 2] for i in range(0, len(order), 2)]
    assert all(a.split("-")[0] == b.split("-")[0] for a, b in pairs)


def test_session_store_lock_and_user_token(tmp_path):
    from src.application.services.daily_session_store import file_lock

    with file_lock(tmp_path / "s" / ".lock"):
        assert (tmp_path / "s" / ".lock").exists()
    assert file_locks.user_token()


def test_daily_cli_imports():
    from src.interfaces.cli import daily_commands, setup_commands  # noqa: F401


def test_render_lock_is_exclusive_between_processes(tmp_path):
    from src.infrastructure.video.render import _lock

    path = tmp_path / "render.lock"
    child = """
import sys
from pathlib import Path
from src.infrastructure.video.render import RenderError, _lock

try:
    with _lock(Path(sys.argv[1])):
        print("acquired")
except RenderError as exc:
    if "already running" not in str(exc):
        raise
    print("busy")
"""

    def attempt():
        result = subprocess.run(
            [sys.executable, "-c", child, str(path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        return result.stdout.strip()

    with _lock(path) as fd:
        assert isinstance(fd, int)
        assert attempt() == "busy"
    assert attempt() == "acquired"
