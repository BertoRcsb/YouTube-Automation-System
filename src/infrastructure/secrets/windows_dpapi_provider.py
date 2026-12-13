"""SecretProvider backed by Windows DPAPI for WSL/Windows hosts.

The secret value is sent to PowerShell through stdin and is never placed in a
command-line argument, environment variable, path, or log message.  The blob
written below ``LOCALAPPDATA`` is encrypted for the current Windows user by
DPAPI and cannot be decrypted by another user account.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from typing import Final

from src.infrastructure.secrets.keyring_provider import SecretNotFoundError


class WindowsDpapiBackendError(RuntimeError):
    """Raised when the Windows DPAPI backend is unavailable or fails closed."""


_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_.-]{1,200}$")

# This script is constant: no key or secret is interpolated into it.  Requests
# are UTF-8 JSON wrapped in base64 on stdin.  Successful ``get`` responses are
# also base64, avoiding console-encoding corruption without exposing a value in
# argv.  Error output is deliberately generic so PowerShell never logs a value.
_POWERSHELL_SCRIPT: Final[str] = r"""
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Security
    $requestB64 = [Console]::In.ReadToEnd().Trim()
    $requestJson = [Text.Encoding]::UTF8.GetString(
        [Convert]::FromBase64String($requestB64)
    )
    $request = $requestJson | ConvertFrom-Json
    $key = [string]$request.key
    if ($key -notmatch '^[A-Za-z0-9_.-]{1,200}$') {
        exit 4
    }

    $root = Join-Path $env:LOCALAPPDATA 'YouTubeAutomation\secrets'
    $path = Join-Path $root ($key + '.dpapi')
    $entropy = [Text.Encoding]::UTF8.GetBytes('youtube-automation:dpapi:v1')

    switch ([string]$request.operation) {
        'get' {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
                exit 3
            }
            $cipher = [IO.File]::ReadAllBytes($path)
            $plain = [Security.Cryptography.ProtectedData]::Unprotect(
                $cipher,
                $entropy,
                [Security.Cryptography.DataProtectionScope]::CurrentUser
            )
            try {
                [Console]::Out.Write([Convert]::ToBase64String($plain))
            }
            finally {
                [Array]::Clear($plain, 0, $plain.Length)
            }
        }
        'set' {
            [IO.Directory]::CreateDirectory($root) | Out-Null
            $plain = [Convert]::FromBase64String([string]$request.value_b64)
            try {
                $cipher = [Security.Cryptography.ProtectedData]::Protect(
                    $plain,
                    $entropy,
                    [Security.Cryptography.DataProtectionScope]::CurrentUser
                )
                $temp = $path + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
                try {
                    [IO.File]::WriteAllBytes($temp, $cipher)
                    Move-Item -LiteralPath $temp -Destination $path -Force
                }
                finally {
                    if (Test-Path -LiteralPath $temp) {
                        Remove-Item -LiteralPath $temp -Force
                    }
                }
            }
            finally {
                [Array]::Clear($plain, 0, $plain.Length)
            }
            [Console]::Out.Write('ok')
        }
        'exists' {
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                [Console]::Out.Write('1')
            }
            else {
                [Console]::Out.Write('0')
            }
        }
        default {
            exit 4
        }
    }
}
catch {
    [Console]::Error.Write('Windows DPAPI operation failed')
    exit 2
}
"""


class WindowsDpapiSecretProvider:
    """Store secrets as Windows CurrentUser DPAPI blobs.

    This provider is intended for native Windows and WSL installations where
    ``powershell.exe`` is available. It does not fall back to plaintext or any
    other backend.
    """

    def __init__(self, executable: str | None = None, timeout_seconds: int = 30):
        configured = executable or os.environ.get("WINDOWS_POWERSHELL_EXECUTABLE")
        self._executable = configured or shutil.which("powershell.exe") or ""
        self._timeout_seconds = timeout_seconds
        if not self._executable:
            raise WindowsDpapiBackendError(
                "Windows DPAPI requires powershell.exe; no secure fallback was used"
            )

    @staticmethod
    def _validate_key(key: str) -> None:
        if not isinstance(key, str) or not _KEY_PATTERN.fullmatch(key):
            raise ValueError(
                "Secret key must contain only letters, digits, '.', '_' or '-' "
                "and be at most 200 characters"
            )

    def _invoke(self, operation: str, key: str, value: str | None = None) -> str:
        self._validate_key(key)
        request: dict[str, str] = {"operation": operation, "key": key}
        if value is not None:
            request["value_b64"] = base64.b64encode(value.encode("utf-8")).decode("ascii")
        request_b64 = base64.b64encode(
            json.dumps(request, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        encoded_script = base64.b64encode(_POWERSHELL_SCRIPT.encode("utf-16-le")).decode(
            "ascii"
        )

        try:
            result = subprocess.run(
                [
                    self._executable,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-EncodedCommand",
                    encoded_script,
                ],
                input=request_b64,
                capture_output=True,
                text=True,
                encoding="utf-8",
                # Windows PowerShell may emit localized diagnostics using the
                # active OEM code page. Stdout is deliberately ASCII/base64;
                # tolerate undecodable stderr bytes because stderr is never
                # surfaced or parsed.
                errors="replace",
                timeout=self._timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise WindowsDpapiBackendError(
                "Windows DPAPI process could not be executed; no fallback was used"
            ) from exc

        if result.returncode == 3:
            raise SecretNotFoundError(f"Secret '{key}' not found in Windows DPAPI store")
        if result.returncode != 0:
            raise WindowsDpapiBackendError(
                f"Windows DPAPI operation failed with status {result.returncode}; "
                "no fallback was used"
            )
        return result.stdout

    async def get(self, key: str) -> str:
        """Retrieve and decrypt a secret for the current Windows user."""
        encoded_value = self._invoke("get", key)
        try:
            return base64.b64decode(encoded_value, validate=True).decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise WindowsDpapiBackendError(
                "Windows DPAPI returned an invalid response; no fallback was used"
            ) from exc

    async def set(self, key: str, value: str) -> None:
        """Encrypt and atomically store a secret for the current Windows user."""
        if not isinstance(value, str):
            raise TypeError("Secret value must be a string")
        self._invoke("set", key, value)

    async def exists(self, key: str) -> bool:
        """Return whether an encrypted blob exists without decrypting it."""
        result = self._invoke("exists", key)
        if result not in {"0", "1"}:
            raise WindowsDpapiBackendError(
                "Windows DPAPI returned an invalid response; no fallback was used"
            )
        return result == "1"


__all__ = ["WindowsDpapiBackendError", "WindowsDpapiSecretProvider"]
