"""Transport: run a PowerShell UI Automation script against the owner's
already-logged-in Edge, from WSL, via `powershell.exe`.

Two things about this transport were only discovered by actually running it
on 2026-11-20 and are load-bearing for every script in `scripts/`:

1. `.ps1` *files* are blocked by this host's PowerShell execution policy
   (`UnauthorizedAccess`). Only passing the script text inline via
   `-Command` runs at all. So the `.ps1` files under `scripts/` are read as
   plain text and passed as the `-Command` argument -- never executed as
   files, never written to `/tmp`.
2. PowerShell's console defaults to the OEM codepage, not UTF-8. Studio
   window titles and element names are routinely accented Portuguese, so
   every script prepends `[Console]::OutputEncoding = ...UTF8Encoding`
   itself; this bridge additionally decodes with `errors="replace"` so a
   decode edge case degrades a character instead of raising.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).parent / "scripts"


class UiaBridgeError(RuntimeError):
    """Raised when the PowerShell/UIA transport itself fails (not a Studio
    semantic error -- those are raised by `StudioSurface`)."""


@dataclass
class UiaBridge:
    timeout_seconds: float = 20.0

    # UI Automation targets one interactive desktop. Never let concurrent
    # callers race focus or read/write against the same authenticated Edge.
    _desktop_lock = threading.Lock()

    def _powershell(self) -> str:
        path = shutil.which("powershell.exe")
        if not path:
            raise UiaBridgeError("powershell.exe not found on PATH; cannot reach Windows from WSL")
        return path

    @staticmethod
    def quote(value: str) -> str:
        """Single-quote a literal for safe interpolation into a PowerShell
        parameter list (doubling embedded quotes, the PowerShell escape)."""
        return "'" + str(value).replace("'", "''") + "'"

    def run(self, script: str, params: str = "") -> str:
        """Run `script` (PowerShell source, not a file path) as a script
        block via the call operator (`& { <script> } <params>`), so the
        script's own `param(...)` block still binds normally -- but ONLY if
        `param(...)` is the first statement in `script`; PowerShell only
        recognizes it as the formal-parameter declaration in that position
        (any other statement first and it silently becomes a no-op call,
        leaving every parameter unbound and empty). `params` must already be
        a safely-quoted PowerShell argument string (build it with
        `self.quote()` per value). Returns stdout; raises `UiaBridgeError` on
        a non-zero exit or transport failure.
        """
        powershell = self._powershell()
        command = ("& {" + "\n" + script + "\n" + "} " + params).strip()
        try:
            with self._desktop_lock:
                result = subprocess.run(
                    [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout_seconds,
                )
        except subprocess.TimeoutExpired as exc:
            raise UiaBridgeError(f"powershell.exe timed out after {self.timeout_seconds}s") from exc
        except OSError as exc:
            raise UiaBridgeError(f"failed to invoke powershell.exe: {exc}") from exc

        if result.returncode != 0:
            raise UiaBridgeError(
                f"powershell.exe exited {result.returncode}: {result.stderr.strip() or result.stdout.strip()}"
            )
        return result.stdout

    def run_script_file(self, name: str, params: str = "") -> str:
        """Read `scripts/<name>.ps1` (versioned in this repo, not `/tmp`)
        and run its text via `run()`."""
        path = SCRIPTS_DIR / f"{name}.ps1"
        if not path.is_file():
            raise UiaBridgeError(f"no bundled script named {name!r} under {SCRIPTS_DIR}")
        return self.run(path.read_text(encoding="utf-8"), params)


__all__ = ["UiaBridge", "UiaBridgeError", "SCRIPTS_DIR"]
