"""ImageGenerationProvider that drives the Codex CLI (``codex exec``) without an API key.

The Codex CLI uses the login of the local ChatGPT account (``<codex_home>/auth.json``)
and its built-in ``imagegen`` skill to create the picture. Each image runs in its own
temporary directory, so the output of one call never leaks into another.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, TypeGuard
from zoneinfo import ZoneInfo

import structlog

from src.application.ports.providers import GeneratedImage
from src.application.ports.secret_provider import SecretProvider
from src.infrastructure import file_locks

logger = structlog.get_logger(__name__)

DEFAULT_BINARY = "codex"
DEFAULT_TIMEOUT_S = 300.0
DEFAULT_MODEL_LABEL = "codex-image_gen"
OUTPUT_NAME = "saida.png"
LAST_MESSAGE_NAME = "last_message.txt"
ASPECT_WORDS = {
    "16:9": "horizontal 16:9",
    "9:16": "vertical 9:16",
    "1:1": "quadrada 1:1",
}
CROP_TOLERANCE = 0.02
TAIL_CHARS = 300
TZ = ZoneInfo("America/Sao_Paulo")
USAGE_DIR = "codex"
USAGE_NAME = "image_usage.json"
QUOTA_MARKERS = ("usage limit", "rate limit")
_RETRY_RE = re.compile(r"try again at (.+?)\.?[ \t]*$", re.IGNORECASE | re.MULTILINE)


class CodexImageError(RuntimeError):
    """Raised when the Codex CLI cannot produce a valid image."""


class CodexQuotaError(CodexImageError):
    """Codex account quota (or the local daily cap) is exhausted; retry later.

    ``retry_at`` is the time text Codex printed (e.g. "4:59 AM"), or None.
    """

    def __init__(self, message: str, *, retry_at: str | None = None) -> None:
        super().__init__(message)
        self.retry_at = retry_at


class CodexCliImageProvider:
    """ImageGenerationProvider backed by the local Codex CLI (no API key)."""

    name = "codex"

    def __init__(
        self,
        secret_provider: SecretProvider | None = None,
        *,
        binary: str | None = None,
        timeout_s: float | None = None,
        model: str | None = None,
        codex_home: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.secret_provider = secret_provider
        self.binary = binary or os.getenv("CODEX_CLI_BIN") or DEFAULT_BINARY
        if timeout_s is None:
            timeout_s = float(os.getenv("CODEX_IMAGE_TIMEOUT_S", str(DEFAULT_TIMEOUT_S)))
        self.timeout_s = float(timeout_s)
        self.model = model or os.getenv("CODEX_IMAGE_MODEL") or None
        if codex_home is None:
            env_home = os.getenv("CODEX_HOME")
            codex_home = Path(env_home) if env_home else Path.home() / ".codex"
        self.codex_home = Path(codex_home)
        raw_limit = os.getenv("CODEX_IMAGE_DAILY_LIMIT", "").strip()
        self.daily_limit: int | None = int(raw_limit) if raw_limit else None
        self._clock = clock or _default_clock

    async def is_available(self) -> bool:
        """True when the binary is on PATH and a local login file exists. No network call."""
        if shutil.which(self.binary) is None:
            return False
        return (self.codex_home / "auth.json").is_file()

    async def generate(
        self,
        prompt: str,
        *,
        negative_prompt: str | None = None,
        aspect_ratio: str = "16:9",
        reference_images: list[bytes] | None = None,
        seed: int | None = None,
        n: int = 1,
    ) -> list[GeneratedImage]:
        results: list[GeneratedImage] = []
        for _ in range(n):
            results.append(
                await self._generate_one(
                    prompt,
                    negative_prompt=negative_prompt,
                    aspect_ratio=aspect_ratio,
                    reference_images=reference_images or [],
                )
            )
        return results

    async def edit(self, image: bytes, prompt: str, *, mask: bytes | None = None) -> GeneratedImage:
        raise NotImplementedError(
            "Codex CLI image provider does not support editing; use generate() instead"
        )

    def estimate_cost_usd(self, n: int = 1) -> float:
        return float(os.getenv("CODEX_IMAGE_COST_USD", "0")) * n

    # ------------------------------------------------------------------ internals

    async def _generate_one(
        self,
        prompt: str,
        *,
        negative_prompt: str | None,
        aspect_ratio: str,
        reference_images: list[bytes],
    ) -> GeneratedImage:
        from PIL import Image

        self._check_daily_limit()
        started = time.time()
        with tempfile.TemporaryDirectory(prefix="codex-img-") as tmp:
            tmp_dir = Path(tmp)
            ref_paths = _write_references(tmp_dir, reference_images)
            last_message = tmp_dir / LAST_MESSAGE_NAME
            args = [
                self.binary,
                "exec",
                "--skip-git-repo-check",
                "--ephemeral",
                "-s",
                "workspace-write",
                "-C",
                str(tmp_dir),
                "-o",
                str(last_message),
            ]
            if self.model:
                args += ["-m", self.model]
            for ref in ref_paths:
                args += ["-i", str(ref)]
            args.append("-")

            instruction = _build_instruction(prompt, negative_prompt, aspect_ratio)
            duration_start = time.monotonic()
            await self._run(args, instruction.encode("utf-8"))
            duration_s = time.monotonic() - duration_start

            data = self._read_output(tmp_dir, started, last_message)

        image_bytes, width, height = _validate_and_fit(data, aspect_ratio, Image)
        self._record_usage()
        logger.info(
            "codex_image_generated", width=width, height=height, duration_s=round(duration_s, 2)
        )
        return GeneratedImage(
            image_bytes=image_bytes,
            mime="image/png",
            provider=self.name,
            model=self.model or DEFAULT_MODEL_LABEL,
            prompt=prompt,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            cost_usd_estimate=0.0,
            request_id=None,
            raw={"duration_s": duration_s, "source": "codex_exec"},
        )

    async def _run(self, args: list[str], stdin_data: bytes) -> None:
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise CodexImageError(f"Codex CLI nao encontrado: {self.binary}") from exc

        try:
            _, stderr = await asyncio.wait_for(proc.communicate(stdin_data), timeout=self.timeout_s)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise CodexImageError(
                f"Codex CLI excedeu o tempo limite de {self.timeout_s:g}s"
            ) from exc
        except asyncio.CancelledError:
            proc.kill()
            raise

        if proc.returncode != 0:
            text = _decode(stderr)
            if _is_quota_text(text):
                raise _quota_error_from_text(text)
            tail = _tail(stderr)
            raise CodexImageError(f"Codex CLI saiu com codigo {proc.returncode}: {tail}")

    def _read_output(self, tmp_dir: Path, started: float, last_message: Path) -> bytes:
        expected = tmp_dir / OUTPUT_NAME
        if expected.is_file():
            return expected.read_bytes()

        fallback = self._find_recent_generated(started)
        if fallback is not None:
            logger.info("codex_image_fallback_used")
            return fallback.read_bytes()

        message = ""
        if last_message.is_file():
            message = last_message.read_text(encoding="utf-8", errors="replace")
        if _is_quota_text(message):
            raise _quota_error_from_text(message)
        raise CodexImageError(
            f"Codex CLI nao gerou imagem. Mensagem: {message[:TAIL_CHARS].strip()}"
        )

    def _find_recent_generated(self, started: float) -> Path | None:
        root = self.codex_home / "generated_images"
        try:
            candidates = [
                p for p in root.glob("*/*.png") if p.is_file() and p.stat().st_mtime >= started
            ]
        except OSError:
            return None
        if not candidates:
            return None
        return max(candidates, key=lambda p: p.stat().st_mtime)

    # ----------------------------------------------------- daily cap (persisted)

    def usage_today(self) -> int:
        """Valid images generated today (America/Sao_Paulo), from the persisted counter."""
        with self._usage_lock() as path:
            return self._read_usage(path).get(self._day_key(), 0)

    def _day_key(self) -> str:
        return self._clock().astimezone(TZ).strftime("%Y-%m-%d")

    def _check_daily_limit(self) -> None:
        """Refuse before any subprocess runs when today's count already reached the cap."""
        if self.daily_limit is None:
            return
        with self._usage_lock() as path:
            count = self._read_usage(path).get(self._day_key(), 0)
        if count >= self.daily_limit:
            raise CodexQuotaError(
                f"Teto diário de imagens do Codex atingido ({count})", retry_at=None
            )

    def _record_usage(self) -> None:
        """Count one generation; called only after a valid image was produced."""
        with self._usage_lock() as path:
            usage = self._read_usage(path)
            day = self._day_key()
            usage[day] = usage.get(day, 0) + 1
            _save_usage(path, usage)

    @contextmanager
    def _usage_lock(self) -> Iterator[Path]:
        path = _usage_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(path.name + ".lock")
        handle = open(lock_path, "a+", encoding="utf-8")  # noqa: SIM115 - released in finally
        try:
            file_locks.lock(handle)
            yield path
        finally:
            file_locks.unlock(handle)
            handle.close()

    def _read_usage(self, path: Path) -> dict[str, int]:
        """Counter map, or {} when absent. A corrupt file is moved aside, never deleted."""
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            data = None
        if not _valid_usage(data):
            _quarantine(path)
            return {}
        return data


# ---------------------------------------------------------------------- helpers


def _default_clock() -> datetime:
    return datetime.now(TZ)


def _usage_path() -> Path:
    return Path(os.getenv("STORAGE_PATH", "storage")) / USAGE_DIR / USAGE_NAME


def _valid_usage(data: Any) -> TypeGuard[dict[str, int]]:
    return isinstance(data, dict) and all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
        for k, v in data.items()
    )


def _quarantine(path: Path) -> None:
    target = path.with_name(path.name + ".corrupt")
    n = 1
    while target.exists():
        target = path.with_name(f"{path.name}.corrupt.{n}")
        n += 1
    os.replace(path, target)
    logger.warning("codex_image_usage_corrupt_quarantined", moved_to=str(target))


def _save_usage(path: Path, usage: dict[str, int]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".image_usage-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(usage, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _decode(data: bytes | None) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace").strip()


def _is_quota_text(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in QUOTA_MARKERS)


def _quota_error_from_text(text: str) -> CodexQuotaError:
    match = _RETRY_RE.search(text)
    retry_at = match.group(1).strip() if match else None
    if retry_at:
        return CodexQuotaError(
            f"Cota do Codex esgotada; tente de novo às {retry_at}", retry_at=retry_at
        )
    return CodexQuotaError("Cota do Codex esgotada; tente de novo mais tarde", retry_at=None)


def _tail(data: bytes | None) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace")[-TAIL_CHARS:].strip()


def _build_instruction(prompt: str, negative_prompt: str | None, aspect_ratio: str) -> str:
    words = ASPECT_WORDS.get(aspect_ratio, f"proporcao {aspect_ratio}")
    text = (
        f"Use a skill imagegen para gerar UMA imagem ({words}) e salve em ./{OUTPUT_NAME} neste diretorio. "
        f"Prompt da imagem: {prompt}."
    )
    if negative_prompt:
        text += f" Evite: {negative_prompt}."
    text += " Responda so com o caminho do arquivo salvo."
    return text


def _write_references(tmp_dir: Path, reference_images: list[bytes]) -> list[Path]:
    from PIL import Image

    paths: list[Path] = []
    for index, data in enumerate(reference_images):
        path = tmp_dir / f"ref_{index}.png"
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception as exc:
            raise CodexImageError(f"imagem de referencia {index} invalida") from exc
        img.convert("RGB").save(path, format="PNG")
        paths.append(path)
    return paths


def _validate_and_fit(data: bytes, aspect_ratio: str, image_module: Any) -> tuple[bytes, int, int]:
    try:
        probe = image_module.open(io.BytesIO(data))
        probe.verify()
        img = image_module.open(io.BytesIO(data))
        img.load()
    except Exception as exc:
        raise CodexImageError("Codex CLI devolveu um arquivo de imagem invalido") from exc

    is_png = img.format == "PNG"
    target = _parse_ratio(aspect_ratio)
    cropped = _center_crop(img, target)
    if cropped is img and is_png:
        return data, img.width, img.height

    buf = io.BytesIO()
    cropped.convert("RGB").save(buf, format="PNG")
    return buf.getvalue(), cropped.width, cropped.height


def _parse_ratio(aspect_ratio: str) -> float:
    try:
        w_text, h_text = aspect_ratio.split(":")
        ratio = float(w_text) / float(h_text)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"aspect_ratio invalido: {aspect_ratio!r}") from exc
    return ratio


def _center_crop(img: Any, target_ratio: float) -> Any:
    width, height = img.size
    current_ratio = width / height
    if abs(current_ratio / target_ratio - 1) <= CROP_TOLERANCE:
        return img
    if current_ratio > target_ratio:
        new_width = int(height * target_ratio)
        left = (width - new_width) // 2
        return img.crop((left, 0, left + new_width, height))
    new_height = int(width / target_ratio)
    top = (height - new_height) // 2
    return img.crop((0, top, width, top + new_height))
