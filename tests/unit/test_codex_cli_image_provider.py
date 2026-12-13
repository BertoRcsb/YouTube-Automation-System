"""Unit tests for CodexCliImageProvider. The Codex CLI is always replaced by a fake process."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from src.infrastructure.ai import codex_cli_image_provider as mod
from src.infrastructure.ai.codex_cli_image_provider import (
    CodexCliImageProvider,
    CodexImageError,
    CodexQuotaError,
)

TZ_SP = ZoneInfo("America/Sao_Paulo")
REAL_QUOTA_STDERR = (
    b"ERROR: You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
    b"visit https://chatgpt.com/settings/usage to purchase more credits or try again at 4:59 AM."
)


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    """Daily counter goes to a tmp storage, never to the repo; no cap unless a test sets one."""
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.delenv("CODEX_IMAGE_DAILY_LIMIT", raising=False)


def _usage_file(tmp_path: Path) -> Path:
    return tmp_path / "storage" / "codex" / "image_usage.json"


def _png_bytes(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(10, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _arg_after(args: tuple, flag: str) -> str:
    return args[args.index(flag) + 1]


class _FakeProcess:
    """Stand-in for asyncio.subprocess.Process."""

    def __init__(self, behavior: dict, tmp_dir: Path | None):
        self.behavior = behavior
        self.tmp_dir = tmp_dir
        self.returncode: int | None = None
        self.killed = False
        self.stdin_data: bytes | None = None

    async def communicate(self, data: bytes | None = None):
        self.stdin_data = data
        if self.behavior.get("sleep"):
            await asyncio.sleep(self.behavior["sleep"])
        if self.tmp_dir is not None:
            if self.behavior.get("write_png") is not None:
                (self.tmp_dir / "saida.png").write_bytes(self.behavior["write_png"])
            if self.behavior.get("last_message") is not None:
                (self.tmp_dir / "last_message.txt").write_text(
                    self.behavior["last_message"], encoding="utf-8"
                )
        self.returncode = self.behavior.get("returncode", 0)
        return b"", self.behavior.get("stderr", b"")

    def kill(self):
        self.killed = True

    async def wait(self):
        return self.returncode


def _install_fake(monkeypatch, behavior: dict) -> dict:
    """Replace create_subprocess_exec; records args and the fake process."""
    record: dict = {"calls": 0}

    async def fake_exec(*args, **kwargs):
        record["calls"] += 1
        record["args"] = args
        tmp_dir = Path(_arg_after(args, "-C"))
        proc = _FakeProcess(behavior, tmp_dir)
        record["proc"] = proc
        return proc

    monkeypatch.setattr(mod.asyncio, "create_subprocess_exec", fake_exec)
    return record


def _provider(tmp_path: Path, **kwargs) -> CodexCliImageProvider:
    return CodexCliImageProvider(binary="codex", codex_home=tmp_path, timeout_s=5, **kwargs)


@pytest.mark.asyncio
async def test_success_16_9_returns_generated_image(monkeypatch, tmp_path):
    record = _install_fake(monkeypatch, {"write_png": _png_bytes(1536, 1024)})

    results = await _provider(tmp_path).generate("capa epica de guerra", aspect_ratio="16:9")

    assert len(results) == 1
    image = results[0]
    assert image.provider == "codex"
    assert image.mime == "image/png"
    assert image.cost_usd_estimate == 0.0
    assert image.model == "codex-image_gen"
    assert image.prompt == "capa epica de guerra"
    assert abs(image.width / image.height - 16 / 9) < 0.02
    assert Image.open(io.BytesIO(image.image_bytes)).format == "PNG"
    assert record["args"][:2] == ("codex", "exec")
    assert "-s" in record["args"] and "workspace-write" in record["args"]
    assert record["args"][-1] == "-"
    assert b"capa epica de guerra" in record["proc"].stdin_data


@pytest.mark.asyncio
async def test_vertical_9_16_stays_vertical(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"write_png": _png_bytes(1024, 1536)})

    results = await _provider(tmp_path).generate("short vertical", aspect_ratio="9:16")

    image = results[0]
    assert image.height > image.width
    assert abs(image.width / image.height - 9 / 16) < 0.02


@pytest.mark.asyncio
async def test_nonzero_exit_raises(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"returncode": 1, "stderr": b"boom: login expirado"})

    with pytest.raises(CodexImageError, match="codigo 1"):
        await _provider(tmp_path).generate("prompt")


@pytest.mark.asyncio
async def test_timeout_kills_process_and_raises(monkeypatch, tmp_path):
    record = _install_fake(monkeypatch, {"sleep": 10})

    with pytest.raises(CodexImageError, match="tempo limite"):
        await CodexCliImageProvider(binary="codex", codex_home=tmp_path, timeout_s=0.05).generate(
            "prompt"
        )

    assert record["proc"].killed is True


@pytest.mark.asyncio
async def test_no_output_file_reports_last_message(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"last_message": "Recusado pelo filtro de seguranca"})

    with pytest.raises(CodexImageError, match="Recusado pelo filtro de seguranca"):
        await _provider(tmp_path).generate("prompt")


@pytest.mark.asyncio
async def test_invalid_bytes_raise(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"write_png": b"isso nao e uma imagem"})

    with pytest.raises(CodexImageError, match="invalido"):
        await _provider(tmp_path).generate("prompt")


@pytest.mark.asyncio
async def test_is_available_requires_binary_and_auth_file(monkeypatch, tmp_path):
    provider = _provider(tmp_path)

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/codex")
    assert await provider.is_available() is False  # no auth.json yet

    (tmp_path / "auth.json").write_text('{"fake": true}', encoding="utf-8")
    assert await provider.is_available() is True

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert await provider.is_available() is False


@pytest.mark.asyncio
async def test_edit_is_not_supported(tmp_path):
    with pytest.raises(NotImplementedError):
        await _provider(tmp_path).edit(b"x", "prompt")


@pytest.mark.asyncio
async def test_reference_images_become_i_arguments(monkeypatch, tmp_path):
    record = _install_fake(monkeypatch, {"write_png": _png_bytes(1536, 1024)})
    refs = [_png_bytes(64, 64), _png_bytes(32, 32)]

    await _provider(tmp_path).generate("prompt", reference_images=refs)

    args = record["args"]
    image_flags = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
    assert len(image_flags) == 2
    assert [Path(p).name for p in image_flags] == ["ref_0.png", "ref_1.png"]


@pytest.mark.asyncio
async def test_real_quota_message_on_stderr_raises_quota_error(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"returncode": 1, "stderr": REAL_QUOTA_STDERR})

    with pytest.raises(CodexQuotaError) as info:
        await _provider(tmp_path).generate("prompt")

    assert info.value.retry_at == "4:59 AM"
    assert "tente de novo às 4:59 AM" in str(info.value)
    assert isinstance(info.value, CodexImageError)


@pytest.mark.asyncio
async def test_usage_limit_in_last_message_without_file_raises_quota_error(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"last_message": "You've hit your usage limit."})

    with pytest.raises(CodexQuotaError) as info:
        await _provider(tmp_path).generate("prompt")

    assert info.value.retry_at is None


@pytest.mark.asyncio
async def test_failed_generation_does_not_count_usage(monkeypatch, tmp_path):
    _install_fake(monkeypatch, {"returncode": 1, "stderr": b"boom"})

    with pytest.raises(CodexImageError):
        await _provider(tmp_path).generate("prompt")

    assert _provider(tmp_path).usage_today() == 0
    assert not _usage_file(tmp_path).exists()


@pytest.mark.asyncio
async def test_daily_limit_one_blocks_second_generation_without_subprocess(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_IMAGE_DAILY_LIMIT", "1")
    record = _install_fake(monkeypatch, {"write_png": _png_bytes(1536, 1024)})
    provider = _provider(tmp_path, clock=lambda: datetime(2026, 12, 11, 9, 0, tzinfo=TZ_SP))

    await provider.generate("primeira")
    assert provider.usage_today() == 1
    assert record["calls"] == 1

    with pytest.raises(CodexQuotaError, match="Teto diário de imagens do Codex atingido \\(1\\)"):
        await provider.generate("segunda")

    assert record["calls"] == 1
    assert provider.usage_today() == 1
    assert json.loads(_usage_file(tmp_path).read_text(encoding="utf-8")) == {"2026-12-11": 1}


@pytest.mark.asyncio
async def test_without_daily_limit_env_nothing_is_capped(monkeypatch, tmp_path):
    record = _install_fake(monkeypatch, {"write_png": _png_bytes(1536, 1024)})
    provider = _provider(tmp_path)

    for _ in range(3):
        await provider.generate("prompt")

    assert record["calls"] == 3
    assert provider.usage_today() == 3


@pytest.mark.asyncio
async def test_usage_counter_is_per_day_in_sao_paulo(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_IMAGE_DAILY_LIMIT", "1")
    _install_fake(monkeypatch, {"write_png": _png_bytes(1536, 1024)})
    now = {"value": datetime(2026, 12, 10, 23, 30, tzinfo=TZ_SP)}
    provider = _provider(tmp_path, clock=lambda: now["value"])

    await provider.generate("ontem a noite")
    assert provider.usage_today() == 1

    with pytest.raises(CodexQuotaError):
        await provider.generate("ainda ontem")

    now["value"] = datetime(2026, 12, 11, 0, 5, tzinfo=TZ_SP)
    assert provider.usage_today() == 0
    await provider.generate("hoje, outro dia")

    data = json.loads(_usage_file(tmp_path).read_text(encoding="utf-8"))
    assert data == {"2026-12-10": 1, "2026-12-11": 1}
