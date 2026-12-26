"""LLMProvider implementations that drive local text CLIs (``claude -p``, ``codex exec``).

They authenticate with the local CLI login, so no API key is needed. The prompt goes
through stdin, the CLIs run without tools, and each call has a timeout. Error messages
never include the answer text, keys or tokens.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

CLAUDE_DEFAULT_BINARY = "claude"
CODEX_DEFAULT_BINARY = "codex"
DEFAULT_TIMEOUT_S = 180.0
OUTPUT_NAME = "resposta.txt"


class CliTextError(RuntimeError):
    """Raised when a text CLI fails, times out or returns no usable answer."""


def _clean_env() -> dict[str, str]:
    """Environment for the CLI child: the parent's own Claude Code session variables are removed.

    Inside a Claude Code session those variables (``CLAUDECODE``, ``CLAUDE_CODE_*``) make a nested
    ``claude -p`` fail with "Credit balance is too low" even though the login is fine (found on
    2026-12-11); a clean environment, as the Hermes cron has, answers normally.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if key != "CLAUDECODE" and not key.startswith("CLAUDE_CODE_")
    }


async def _run_cli(
    args: list[str], *, stdin_data: bytes, timeout_s: float, label: str
) -> tuple[bytes, int]:
    """Run a CLI with the prompt on stdin. Returns (stdout, returncode); stderr is not kept."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_clean_env(),
        )
    except FileNotFoundError as exc:
        raise CliTextError(f"{label} nao encontrado: {args[0]}") from exc

    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(stdin_data), timeout=timeout_s)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise CliTextError(f"{label} excedeu o tempo limite de {timeout_s:g}s") from exc
    except asyncio.CancelledError:
        proc.kill()
        raise
    returncode = proc.returncode
    if returncode is None:
        raise CliTextError(f"{label} terminou sem código de saída confirmado")
    return stdout, returncode


def _with_system(prompt: str, metadata: dict[str, Any]) -> str:
    system = metadata.get("system")
    return f"{system}\n\n{prompt}" if system else prompt


def _extract_json(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise CliTextError("resposta sem JSON")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise CliTextError("JSON invalido na resposta") from exc
    if not isinstance(data, dict):
        raise CliTextError("JSON da resposta nao e um objeto")
    return data


def _build_result(
    text: str,
    metadata: dict[str, Any],
    *,
    provider: str,
    model: str,
    usage: dict[str, Any],
) -> dict[str, Any]:
    json_payload = _extract_json(text) if metadata.get("json_schema") else None
    return {
        "text": text,
        "json": json_payload,
        "provider": provider,
        "model": model,
        "usage": usage,
    }


def _claude_failure(returncode: int, payload: Any) -> str:
    """Short reason for a failed ``claude -p``: the API's own message (never the prompt or keys)."""
    reason = ""
    if isinstance(payload, dict):
        reason = " ".join(str(payload.get("result") or "").split())[:120]
    if reason and not any(token in reason for token in ("sk-", "Bearer", "AIza")):
        return f"Claude CLI falhou (codigo {returncode}): {reason}"
    return f"Claude CLI saiu com codigo {returncode}"


class ClaudeCliTextProvider:
    """LLMProvider backed by ``claude -p`` (Claude Code login, no API key, no tools)."""

    name = "claude-cli"

    def __init__(
        self,
        secret_provider: Any = None,
        *,
        binary: str | None = None,
        timeout_s: float | None = None,
        model: str | None = None,
    ):
        self.secret_provider = secret_provider  # unused: the CLI keeps its own login
        self.binary = binary or os.getenv("CLAUDE_CLI_BIN") or CLAUDE_DEFAULT_BINARY
        if timeout_s is None:
            timeout_s = float(os.getenv("CLAUDE_CLI_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)))
        self.timeout_s = float(timeout_s)
        self.model = model or os.getenv("CLAUDE_CLI_TEXT_MODEL") or None

    async def is_available(self) -> bool:
        """True when the binary is on PATH. No network call."""
        return shutil.which(self.binary) is not None

    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        metadata = metadata or {}
        args = [self.binary, "-p", "--output-format", "json", "--tools", ""]
        if self.model:
            args += ["--model", self.model]

        stdout, returncode = await _run_cli(
            args,
            stdin_data=_with_system(prompt, metadata).encode("utf-8"),
            timeout_s=self.timeout_s,
            label="Claude CLI",
        )
        try:
            payload = json.loads(stdout.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            payload = None
        if returncode != 0 or not isinstance(payload, dict) or payload.get("is_error"):
            raise CliTextError(_claude_failure(returncode, payload))

        text = str(payload.get("result") or "").strip()
        if not text:
            raise CliTextError("Claude CLI devolveu resposta vazia")

        raw_usage = payload.get("usage")
        usage: dict[str, Any] = {}
        if isinstance(raw_usage, dict):
            usage = {
                "input_tokens": raw_usage.get("input_tokens"),
                "output_tokens": raw_usage.get("output_tokens"),
            }
        return _build_result(
            text,
            metadata,
            provider=self.name,
            model=self.model or "default",
            usage=usage,
        )


class CodexCliTextProvider:
    """LLMProvider backed by ``codex exec`` (ChatGPT login, no API key, read-only sandbox)."""

    name = "codex-cli"

    def __init__(
        self,
        secret_provider: Any = None,
        *,
        binary: str | None = None,
        timeout_s: float | None = None,
        model: str | None = None,
    ):
        self.secret_provider = secret_provider  # unused: the CLI keeps its own login
        self.binary = binary or os.getenv("CODEX_CLI_BIN") or CODEX_DEFAULT_BINARY
        if timeout_s is None:
            timeout_s = float(os.getenv("CODEX_TEXT_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)))
        self.timeout_s = float(timeout_s)
        self.model = model or os.getenv("CODEX_TEXT_MODEL") or None

    async def is_available(self) -> bool:
        """True when the binary is on PATH. No network call."""
        return shutil.which(self.binary) is not None

    async def generate(
        self, prompt: str, *, metadata: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        metadata = metadata or {}
        with tempfile.TemporaryDirectory(prefix="codex-txt-") as tmp:
            tmp_dir = Path(tmp)
            output = tmp_dir / OUTPUT_NAME
            args = [
                self.binary,
                "exec",
                "--skip-git-repo-check",
                "--ephemeral",
                "-s",
                "read-only",
                "-C",
                str(tmp_dir),
                "-o",
                str(output),
            ]
            if self.model:
                args += ["-m", self.model]
            args.append("-")

            _stdout, returncode = await _run_cli(
                args,
                stdin_data=_with_system(prompt, metadata).encode("utf-8"),
                timeout_s=self.timeout_s,
                label="Codex CLI",
            )
            if returncode != 0:
                raise CliTextError(f"Codex CLI saiu com codigo {returncode}")

            text = (
                output.read_text(encoding="utf-8", errors="replace").strip()
                if output.is_file()
                else ""
            )

        if not text:
            raise CliTextError("Codex CLI devolveu resposta vazia")
        return _build_result(
            text,
            metadata,
            provider=self.name,
            model=self.model or "default",
            usage={},
        )
