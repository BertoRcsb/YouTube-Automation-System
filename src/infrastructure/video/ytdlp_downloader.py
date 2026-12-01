"""Thin wrapper around the yt-dlp binary for downloading reference frames/sections
of already-published YouTube videos (used by the Thumbnail Studio CLI's
``--video-id`` mode to source frames without a local render file).

This machine requires ``--js-runtimes node`` (no deno available) or extraction
silently degrades/fails, so that flag is always included when js_runtimes is set.
"""

from __future__ import annotations

import os
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


class YtDlpError(Exception):
    """Raised when yt-dlp or a dependency (node) is missing, or a download/probe fails."""


class YtDlpDownloader:
    def __init__(self, binary: str | None = None, js_runtimes: str | None = None, cookies: str | None = None):
        self.binary = binary or os.getenv("YTDLP_BIN", "yt-dlp")
        self.js_runtimes = js_runtimes or os.getenv("YTDLP_JS_RUNTIMES", "node")
        self.cookies = cookies or os.getenv("YTDLP_COOKIES")

    def _check_available(self) -> None:
        if shutil.which(self.binary) is None:
            raise YtDlpError(
                f"yt-dlp binary {self.binary!r} not found on PATH. Install it or set YTDLP_BIN."
            )
        if self.js_runtimes and shutil.which("node") is None:
            raise YtDlpError(
                "node is required for yt-dlp's --js-runtimes node extraction path but was not found on PATH."
            )

    def _base_args(self) -> list[str]:
        args: list[str] = []
        if self.js_runtimes:
            args += ["--js-runtimes", self.js_runtimes]
        if self.cookies:
            args += ["--cookies", self.cookies]
        return args

    def _video_url(self, video_id: str) -> str:
        return f"https://www.youtube.com/watch?v={video_id}"

    def download(self, video_id: str, out_dir: str | Path, *, max_height: int | None = None) -> Path:
        self._check_available()
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / "source.mp4"
        format_selector = "bv*+ba/b" if max_height is None else f"bv*[height<={max_height}]+ba/b[height<={max_height}]"
        cmd = [self.binary, *self._base_args(), "-f", format_selector,
            "--merge-output-format",
            "mp4",
            "-o",
            str(target),
            self._video_url(video_id),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            raise YtDlpError(f"yt-dlp download failed for {video_id}: {result.stderr[-500:]}")

        if not target.exists() or target.stat().st_size == 0:
            raise YtDlpError(f"yt-dlp reported success but {target} is missing or empty")

        # Verify duration via ffprobe when available; fall back to the
        # existence/non-empty check above if ffprobe itself is unavailable,
        # to avoid making this downloader depend hard on another wrapper.
        try:
            from src.infrastructure.video.ffprobe import FFProbeWrapper

            probe = FFProbeWrapper.probe_video(str(target))
            if not probe.duration_seconds or probe.duration_seconds <= 0:
                raise YtDlpError(f"Downloaded file {target} has non-positive duration")
        except YtDlpError:
            raise
        except Exception as exc:
            logger.warning("ytdlp_ffprobe_verify_skipped", error=str(exc)[:200])

        return target

    def download_vod(
        self, video_id: str, target: str | Path, *, min_height: int = 720, timeout: float | None = None
    ) -> Path:
        """Download a (possibly very long) own VOD resumably, never below ``min_height``.

        Unlike :meth:`download` this has no 10-minute cap, keeps a stable file name so
        yt-dlp's ``.part`` is resumed, and has no ``/b`` fallback to low quality.
        """
        self._check_available()
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.binary,
            *self._base_args(),
            "--continue",
            "--no-playlist",
            "-f",
            f"bv*[height>={min_height}]+ba",
            "--merge-output-format",
            "mp4",
            "-o",
            str(target),
            self._video_url(video_id),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0:
            raise YtDlpError(f"yt-dlp VOD download failed for {video_id}: {result.stderr[-500:]}")
        if not target.exists() or target.stat().st_size == 0:
            raise YtDlpError(f"yt-dlp reported success but {target} is missing or empty")
        return target

    def download_sections(
        self,
        video_id: str,
        sections: list[tuple[float, float]],
        out_dir: str | Path,
        *,
        max_height: int | None = None,
    ) -> list[Path]:
        self._check_available()
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self.binary, *self._base_args()]
        for start, end in sections:
            cmd += ["--download-sections", f"*{start}-{end}"]
        format_selector = "bv*+ba/b" if max_height is None else f"bv*[height<={max_height}]+ba/b[height<={max_height}]"
        cmd += [
            "--force-keyframes-at-cuts",
            "-f",
            format_selector,
            "--merge-output-format",
            "mp4",
            "-o",
            str(out_dir / "sec_%(section_start)s.%(ext)s"),
            self._video_url(video_id),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            raise YtDlpError(f"yt-dlp download-sections failed for {video_id}: {result.stderr[-500:]}")

        files = sorted(out_dir.glob("sec_*.*"), key=lambda p: p.name)
        manifest = []
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            marker = path.stem.removeprefix("sec_")
            try:
                start = float(marker)
            except ValueError:
                start = None
            manifest.append({"path": str(path), "start_seconds": start, "sha256": digest})
        (out_dir / "segments.manifest.json").write_text(
            json.dumps({"schema_version": 1, "segments": manifest}, indent=2), encoding="utf-8"
        )
        return files

    def probe_duration(self, video_id: str) -> float:
        self._check_available()
        cmd = [
            self.binary,
            *self._base_args(),
            "--skip-download",
            "--print",
            "duration",
            self._video_url(video_id),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            raise YtDlpError(f"yt-dlp probe failed for {video_id}: {result.stderr[-500:]}")
        output = (result.stdout or "").strip().splitlines()
        if not output:
            raise YtDlpError(f"yt-dlp produced no duration output for {video_id}")
        try:
            return float(output[-1].strip())
        except ValueError as exc:
            raise YtDlpError(f"Could not parse duration from yt-dlp output: {output[-1]!r}") from exc
