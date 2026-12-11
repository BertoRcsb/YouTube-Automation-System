"""CLI text providers (claude -p / codex exec) with a fake subprocess. Never runs a real CLI."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from src.infrastructure.ai import cli_text_providers
from src.infrastructure.ai.cli_text_providers import (
    ClaudeCliTextProvider,
    CliTextError,
    CodexCliTextProvider,
)

FAKE_KEY = "sk-fake-should-never-leak"


class _FakeProcess:
    def __init__(self, stdout: bytes = b"", returncode: int = 0, *, hang: bool = False):
        self.stdout = stdout
        self.returncode = returncode
        self.hang = hang
        self.stdin_data: bytes | None = None
        self.killed = False

    async def communicate(self, data: bytes | None = None) -> tuple[bytes, bytes]:
        self.stdin_data = data
        if self.hang:
            await asyncio.sleep(3600)
        return self.stdout, b""

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        return self.returncode


def _install_spawn(
    monkeypatch,
    *,
    stdout: bytes = b"",
    returncode: int = 0,
    hang: bool = False,
    on_spawn=None,
    raise_exc: Exception | None = None,
) -> tuple[list[list[str]], _FakeProcess]:
    calls: list[list[str]] = []
    proc = _FakeProcess(stdout, returncode, hang=hang)

    async def fake_spawn(*args: Any, **kwargs: Any) -> _FakeProcess:
        calls.append(list(args))
        if raise_exc is not None:
            raise raise_exc
        if on_spawn is not None:
            on_spawn(list(args))
        return proc

    monkeypatch.setattr(cli_text_providers.asyncio, "create_subprocess_exec", fake_spawn)
    return calls, proc


def _claude_json(result: str, *, is_error: bool = False) -> bytes:
    return json.dumps(
        {
            "type": "result",
            "is_error": is_error,
            "result": result,
            "usage": {"input_tokens": 11, "output_tokens": 7},
        }
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# claude -p
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_claude_success_reads_result_and_sends_prompt_by_stdin(monkeypatch):
    calls, proc = _install_spawn(monkeypatch, stdout=_claude_json("Olá, mundo"))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    out = await provider.generate("diga oi")

    assert out["text"] == "Olá, mundo"
    assert out["json"] is None
    assert out["provider"] == "claude-cli"
    assert out["usage"] == {"input_tokens": 11, "output_tokens": 7}
    assert proc.stdin_data == b"diga oi"
    args = calls[0]
    assert args[0] == "claude-fake"
    assert "-p" in args
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--tools") + 1] == ""
    assert "--dangerously-skip-permissions" not in args
    assert "diga oi" not in args


@pytest.mark.asyncio
async def test_claude_json_schema_extracts_object_from_prose(monkeypatch):
    _install_spawn(monkeypatch, stdout=_claude_json('Claro! {"ok": true, "n": 2} Pronto.'))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    out = await provider.generate("json", metadata={"json_schema": {"type": "object"}})

    assert out["json"] == {"ok": True, "n": 2}


@pytest.mark.asyncio
async def test_claude_system_is_prefixed_to_prompt(monkeypatch):
    _, proc = _install_spawn(monkeypatch, stdout=_claude_json("ok"))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    await provider.generate("pergunta", metadata={"system": "Seja breve."})

    assert proc.stdin_data == b"Seja breve.\n\npergunta"


@pytest.mark.asyncio
async def test_claude_nonzero_exit_raises(monkeypatch):
    _install_spawn(monkeypatch, returncode=1)
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="codigo 1") as info:
        await provider.generate("x")
    assert FAKE_KEY not in str(info.value)


@pytest.mark.asyncio
async def test_claude_is_error_flag_raises(monkeypatch):
    _install_spawn(monkeypatch, stdout=_claude_json("falhou", is_error=True))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="falhou .*falhou"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_claude_non_json_output_raises(monkeypatch):
    _install_spawn(monkeypatch, stdout=b"isto nao e json")
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="saiu com codigo"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_claude_empty_result_raises(monkeypatch):
    _install_spawn(monkeypatch, stdout=_claude_json("   "))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="resposta vazia"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_claude_timeout_kills_process_and_raises(monkeypatch):
    _, proc = _install_spawn(monkeypatch, hang=True)
    provider = ClaudeCliTextProvider(binary="claude-fake", timeout_s=0.01)

    with pytest.raises(CliTextError, match="tempo limite"):
        await provider.generate("x")
    assert proc.killed is True


@pytest.mark.asyncio
async def test_claude_missing_binary_raises_cli_error(monkeypatch):
    _install_spawn(monkeypatch, raise_exc=FileNotFoundError("claude"))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="nao encontrado"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_claude_is_available_uses_which(monkeypatch):
    provider = ClaudeCliTextProvider(binary="claude-does-not-exist-xyz")
    assert await provider.is_available() is False
    provider_ok = ClaudeCliTextProvider(binary=sys.executable)
    assert await provider_ok.is_available() is True


def test_claude_binary_comes_from_env(monkeypatch):
    monkeypatch.setenv("CLAUDE_CLI_BIN", "/opt/fake/claude")
    assert ClaudeCliTextProvider().binary == "/opt/fake/claude"


# ---------------------------------------------------------------------------
# codex exec
# ---------------------------------------------------------------------------


def _write_codex_output(text: str):
    def _on_spawn(args: list[str]) -> None:
        out_path = Path(args[args.index("-o") + 1])
        out_path.write_text(text, encoding="utf-8")

    return _on_spawn


@pytest.mark.asyncio
async def test_codex_success_reads_output_file_and_sends_prompt_by_stdin(monkeypatch):
    calls, proc = _install_spawn(monkeypatch, on_spawn=_write_codex_output("  resposta do codex  "))
    provider = CodexCliTextProvider(binary="codex-fake")

    out = await provider.generate("pergunta codex")

    assert out["text"] == "resposta do codex"
    assert out["provider"] == "codex-cli"
    assert proc.stdin_data == b"pergunta codex"
    args = calls[0]
    assert args[0] == "codex-fake"
    assert args[1] == "exec"
    assert "--skip-git-repo-check" in args
    assert "--ephemeral" in args
    assert args[args.index("-s") + 1] == "read-only"
    assert "-C" in args and "-o" in args
    assert args[-1] == "-"
    assert "pergunta codex" not in args


@pytest.mark.asyncio
async def test_codex_json_schema_extracts_object(monkeypatch):
    _install_spawn(monkeypatch, on_spawn=_write_codex_output('```json\n{"a": "b"}\n```'))
    provider = CodexCliTextProvider(binary="codex-fake")

    out = await provider.generate("json", metadata={"json_schema": {"type": "object"}})

    assert out["json"] == {"a": "b"}


@pytest.mark.asyncio
async def test_codex_empty_output_raises(monkeypatch):
    _install_spawn(monkeypatch, on_spawn=_write_codex_output("   "))
    provider = CodexCliTextProvider(binary="codex-fake")

    with pytest.raises(CliTextError, match="resposta vazia"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_codex_no_output_file_raises(monkeypatch):
    _install_spawn(monkeypatch)
    provider = CodexCliTextProvider(binary="codex-fake")

    with pytest.raises(CliTextError, match="resposta vazia"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_codex_nonzero_exit_raises(monkeypatch):
    _install_spawn(monkeypatch, returncode=2, on_spawn=_write_codex_output("ok"))
    provider = CodexCliTextProvider(binary="codex-fake")

    with pytest.raises(CliTextError, match="codigo 2"):
        await provider.generate("x")


@pytest.mark.asyncio
async def test_codex_timeout_kills_process_and_raises(monkeypatch):
    _, proc = _install_spawn(monkeypatch, hang=True)
    provider = CodexCliTextProvider(binary="codex-fake", timeout_s=0.01)

    with pytest.raises(CliTextError, match="tempo limite"):
        await provider.generate("x")
    assert proc.killed is True


@pytest.mark.asyncio
async def test_codex_is_available_uses_which(monkeypatch):
    assert await CodexCliTextProvider(binary="codex-does-not-exist-xyz").is_available() is False
    assert await CodexCliTextProvider(binary=sys.executable).is_available() is True


def test_codex_binary_comes_from_env(monkeypatch):
    monkeypatch.setenv("CODEX_CLI_BIN", "/opt/fake/codex")
    assert CodexCliTextProvider().binary == "/opt/fake/codex"


@pytest.mark.asyncio
async def test_claude_error_shows_the_api_reason(monkeypatch):
    _install_spawn(monkeypatch, stdout=_claude_json("Credit balance is too low", is_error=True))
    provider = ClaudeCliTextProvider(binary="claude-fake")

    with pytest.raises(CliTextError, match="Credit balance is too low"):
        await provider.generate("x")


def test_child_environment_drops_the_claude_code_session_variables(monkeypatch):
    from src.infrastructure.ai.cli_text_providers import _clean_env

    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc")
    monkeypatch.setenv("CLAUDE_CLI_BIN", "claude")
    monkeypatch.setenv("HOME_TESTE", "ok")
    env = _clean_env()
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_SESSION_ID" not in env
    assert env["CLAUDE_CLI_BIN"] == "claude" and env["HOME_TESTE"] == "ok"
