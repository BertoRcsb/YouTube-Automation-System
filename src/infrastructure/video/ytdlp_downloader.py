"""Thin wrapper around the yt-dlp binary for downloading reference frames/sections
of already-published YouTube videos (used by the Thumbnail Studio CLI's
``--video-id`` mode to source frames without a local render file).

This machine requires ``--js-runtimes node`` (no deno available) or extraction
silently degrades/fails, so that flag is always included when js_runtimes is set.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


class YtDlpError(Exception):
    """Raised when yt-dlp or a dependency (node) is missing, or a download/probe fails."""


class YtDlpDownloader:
    def __init__(
        self, binary: str | None = None, js_runtimes: str | None = None, cookies: str | None = None
    ):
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

    def download(
        self, video_id: str, out_dir: str | Path, *, max_height: int | None = None
    ) -> Path:
        self._check_available()
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / "source.mp4"
        format_selector = (
            "bv*+ba/b"
            if max_height is None
            else f"bv*[height<={max_height}]+ba/b[height<={max_height}]"
        )
        cmd = [
            self.binary,
            *self._base_args(),
            "-f",
            format_selector,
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
        self,
        video_id: str,
        target: str | Path,
        *,
        min_height: int = 1080,
        timeout: float | None = None,
    ) -> Path:
        """Download a (possibly very long) own VOD resumably, never below ``min_height``.

        Unlike :meth:`download` this has no 10-minute cap, keeps a stable file name so
        yt-dlp's ``.part`` is resumed, and has no ``/b`` fallback to low quality.
        """
        if min_height < 1080:
            raise YtDlpError("Native VOD acquisition requires at least 1080p")
        self._check_available()
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.binary,
            "--ignore-config",
            *(["--js-runtimes", self.js_runtimes] if self.js_runtimes else []),
            "--format-sort-force",
            "-S",
            "res,fps",
            "--continue",
            "--no-playlist",
            "--keep-video",  # keep the streams until the merged file is proven decodable
            "-f",
            f"bv[width>=1080][height>={min_height}]+ba/b[width>=1080][height>={min_height}]",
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
        from src.infrastructure.video.ffprobe import FFProbeWrapper

        try:
            meta = FFProbeWrapper.probe_video(str(target))
        except Exception as exc:
            raise YtDlpError("Unable to verify the native VOD format") from exc
        if (
            min(meta.width, meta.height) < 1080
            or max(meta.width, meta.height) < 1920
            or meta.height < min_height
            or not meta.has_audio
            or meta.duration_seconds <= 0
        ):
            raise YtDlpError("Native VOD does not meet the minimum resolution, audio or duration")
        self.verify_decodable(target)
        for leftover in target.parent.glob(f"{target.stem}.f*.*"):
            leftover.unlink(missing_ok=True)  # proven good: drop the intermediate streams
        return target

    @staticmethod
    def verify_decodable(
        path: str | Path, fractions: tuple[float, ...] = (0.05, 0.25, 0.5, 0.75, 0.95)
    ) -> None:
        """Fail unless a video frame decodes at several points of the declared duration.

        A merged VOD can claim hours of duration while holding minutes of video (the
        HD rendition was still processing when it was fetched); ffprobe's duration
        alone accepts that. Sampling frames across the timeline does not.
        """
        import tempfile

        from src.infrastructure.video.ffprobe import FFProbeWrapper

        path = Path(path)
        duration = float(FFProbeWrapper.probe_video(str(path)).duration_seconds or 0)
        if duration <= 0:
            raise YtDlpError(f"{path} has non-positive duration")
        with tempfile.TemporaryDirectory() as tmp:
            for index, fraction in enumerate(fractions):
                frame = Path(tmp) / f"{index}.jpg"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-y",
                        "-ss",
                        f"{duration * fraction:.2f}",
                        "-i",
                        str(path),
                        "-frames:v",
                        "1",
                        str(frame),
                    ],
                    capture_output=True,
                    timeout=300,
                    check=False,
                )
                if not frame.exists() or frame.stat().st_size == 0:
                    raise YtDlpError(
                        f"{path} is incomplete: no video frame at {fraction:.0%} of its "
                        f"{duration:.0f}s duration (the VOD may still be processing)"
                    )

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
        format_selector = (
            "bv*+ba/b"
            if max_height is None
            else f"bv*[height<={max_height}]+ba/b[height<={max_height}]"
        )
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
            raise YtDlpError(
                f"yt-dlp download-sections failed for {video_id}: {result.stderr[-500:]}"
            )

        files = sorted(out_dir.glob("sec_*.*"), key=lambda p: p.name)
        manifest = []
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            marker = path.stem.removeprefix("sec_")
            segment_start: float | None
            try:
                segment_start = float(marker)
            except ValueError:
                segment_start = None
            manifest.append({"path": str(path), "start_seconds": segment_start, "sha256": digest})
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
            raise YtDlpError(
                f"Could not parse duration from yt-dlp output: {output[-1]!r}"
            ) from exc
