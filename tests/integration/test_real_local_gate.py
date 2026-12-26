"""Blocking local gate: real files, CLI processes, FFmpeg and FFprobe.

Generated inputs are laboratory media, never evidence of gameplay or external
publication. Run without repository conftest to avoid the legacy test doubles.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.application.services.daily_session_store import DailySessionStore
from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID
from src.application.services.narrative_short_renderer import (
    NarrativeRenderError,
    render_narrative_short,
)
from src.infrastructure.video.ffprobe import FFProbeWrapper

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(
    args: list[str],
    root: Path,
    *,
    success: bool = True,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    # Isolate both data and credentials: do not inherit user tokens or .env,
    # even when this gate is collected along with the legacy suite.
    home = root / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "PYTHONPATH": str(ROOT),
        "STORAGE_PATH": str(root / "storage"),
        "PYTHONUTF8": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "SECRET_PROVIDER": "disabled",
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    env.update(env_overrides or {})
    result = subprocess.run(
        args,
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if success:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0, result.stdout
    return result


def _media(root: Path, *args: str, success: bool = True) -> subprocess.CompletedProcess[str]:
    return _run(
        [sys.executable, "-m", "src.interfaces.cli.media_commands", *args],
        root,
        success=success,
    )


def _binary(name: str) -> str:
    path = shutil.which(name)
    assert path, f"Required local media binary missing: {name}"
    return path


def _recording(root: Path, size: str = "1080x1920") -> Path:
    path = root / "source.mp4"
    _run(
        [
            _binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=cyan:s={size}:r=12:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=4",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        root,
    )
    return path


def test_real_cli_ingestion_preserves_source_and_deduplicates(tmp_path):
    source = _recording(tmp_path)
    source_hash = _digest(source)
    original_mtime = source.stat().st_mtime_ns
    first = json.loads(
        _media(
            tmp_path,
            "ingest",
            str(source),
            "--source-kind",
            "ps5_export",
            "--settle-seconds",
            "0",
        ).stdout
    )
    repeated = json.loads(
        _media(
            tmp_path,
            "ingest",
            str(source),
            "--source-kind",
            "ps5_export",
            "--settle-seconds",
            "0",
        ).stdout
    )
    asset, manifest_path = Path(first["asset_path"]), Path(first["manifest_path"])
    manifest = json.loads(manifest_path.read_text())
    assert first["duplicate"] is False
    assert repeated["duplicate"] is True
    assert first["asset_path"] == repeated["asset_path"]
    assert first["sha256"] == repeated["sha256"] == _digest(asset) == source_hash
    assert first["size_bytes"] == asset.stat().st_size == source.stat().st_size
    assert source.stat().st_mtime_ns == original_mtime
    assert asset.parent.parent == tmp_path / "storage" / "incoming"
    assert list(asset.parent.parent.iterdir()) == [asset.parent]
    assert manifest["source_quality_profile"]["width"] == 1080
    assert manifest["source_quality_profile"]["height"] == 1920
    assert manifest["source_quality_profile"]["fps"] == 12
    assert manifest["probe"]["has_audio"] is True
    assert manifest["probe"]["duration_seconds"] == pytest.approx(4, abs=0.1)
    assert manifest["remote_write"] is False
    assert manifest["upscaled"] is False


def test_real_cli_rejects_corrupt_media_without_copying(tmp_path):
    source = _recording(tmp_path)
    # Truncate actual encoded media before invoking the public local CLI.
    with source.open("r+b") as handle:
        handle.truncate(16)
    result = _media(tmp_path, "ingest", str(source), "--settle-seconds", "0", success=False)
    assert "FFProbeError" in result.stderr
    assert not (tmp_path / "storage" / "incoming").exists()
    assert source.stat().st_size == 16


def test_real_native_render_decodes_ingested_bytes_and_blocks_overwrite(tmp_path):
    source = _recording(tmp_path)
    original = _digest(source)
    imported = json.loads(
        _media(
            tmp_path,
            "ingest",
            str(source),
            "--settle-seconds",
            "0",
        ).stdout
    )
    asset = Path(imported["asset_path"])
    output = tmp_path / "native-draft.mp4"
    source_probe = FFProbeWrapper.probe_video(str(asset))
    segments = [{"start": 0.5, "end": 1.5}, {"start": 2.5, "end": 3.5}]
    report = render_narrative_short(asset, output, segments, source_probe)
    probe = json.loads(
        _run(
            [
                _binary("ffprobe"),
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(output),
            ],
            tmp_path,
        ).stdout
    )
    streams = {stream["codec_type"]: stream for stream in probe["streams"]}
    video = streams["video"]
    assert (video["width"], video["height"], video["sample_aspect_ratio"]) == (1080, 1920, "1:1")
    assert video["r_frame_rate"] == "12/1"
    assert "audio" in streams
    assert float(probe["format"]["duration"]) == pytest.approx(2, abs=0.15)
    # Independent full decode, not a status flag or a mocked probe.
    _run(
        [
            _binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "2",
            "-i",
            str(output),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        tmp_path,
    )
    assert report["decoded_full"] and report["active_bounds_samples"] > 0
    assert report["source_crop"] == {"x": 0, "y": 0, "width": 1080, "height": 1920}
    assert report["upscaled"] is False and report["published"] is False
    assert report["edit_timeline"] == [
        {"source_start": 0.5, "source_end": 1.5, "edited_start": 0.0, "edited_end": 1.0},
        {"source_start": 2.5, "source_end": 3.5, "edited_start": 1.0, "edited_end": 2.0},
    ]
    output_hash = _digest(output)
    with pytest.raises(NarrativeRenderError, match="overwrite"):
        render_narrative_short(asset, output, segments, source_probe)
    assert _digest(output) == output_hash
    assert _digest(source) == _digest(asset) == original


def test_real_native_gate_rejects_720p_without_output(tmp_path):
    source = _recording(tmp_path, "720x1280")
    output = tmp_path / "unsupported.mp4"
    with pytest.raises(NarrativeRenderError, match="native 1080x1920"):
        render_narrative_short(
            source,
            output,
            [{"start": 0, "end": 1}],
            FFProbeWrapper.probe_video(str(source)),
        )
    assert not output.exists()


@pytest.mark.parametrize(
    "options",
    [(), ("--privacy", "public"), ("--privacy", "private"), ("--publish-at", "2099-01-05T21:00")],
    ids=["implicit", "public", "private", "scheduled"],
)
def test_real_cli_publication_guard_blocks_without_changing_session(tmp_path, options):
    channel = BERTO_EDITORIAL_CHANNEL_ID
    store = DailySessionStore(tmp_path / "storage" / "live_sessions", channel)
    session_id = store.prepare_id("publication-session", game="Arma Reforger", platform="PS5")
    directory = store.directory(session_id)
    state_path = directory / "daily.json"
    before = state_path.read_bytes()
    original_entries = set(store.root.rglob("*"))

    # The public Click CLI runs in a separate real subprocess. Invoke the same
    # registered group without the __main__ dotenv loader, so repository-local
    # secrets cannot be loaded even by older python-dotenv versions.
    result = _run(
        [
            sys.executable,
            "-c",
            "from src.interfaces.cli.main import cli; cli()",
            "daily",
            "publicar",
            "--session-id",
            session_id,
            *options,
        ],
        tmp_path,
        success=False,
        env_overrides={
            "CHANNEL_PROFILE": str(ROOT / "config" / "channels" / "berto-rcsb-plays.yaml"),
            "YOUTUBE_EXPECTED_CHANNEL_ID": channel,
        },
    )
    # This must be the policy refusal, not an OAuth error or missing secret.
    assert "exige aprovacao especifica" in result.stderr
    assert "inventario remoto" in result.stderr
    assert state_path.read_bytes() == before
    assert not (directory / "packages").exists()
    assert not (store.root / ".publication-schedule.lock").exists()
    assert set(store.root.rglob("*")) == original_entries
