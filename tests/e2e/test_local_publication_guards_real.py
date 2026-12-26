"""Publication refusal contracts executed by real local CLI and media tools.

The generated media is laboratory-only. No service, OAuth, remote channel,
external AI provider, or recorded video from a user is used.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.e2e

# A process audit hook prohibits DNS and socket connections, and records every
# attempted network access. This is an isolation guard, not a simulated API.
NETWORK_GUARD = """
import os
import sys
from pathlib import Path

def reject_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr"}:
        with Path(os.environ["TEST_NETWORK_ATTEMPTS"]).open("a") as log:
            log.write(event + "\\n")
        raise PermissionError("External network forbidden in local contract test")

sys.addaudithook(reject_network)
"""
CLI_ENTRY = """
import runpy
import sys

sys.argv = ["youtube-automation", *sys.argv[1:]]
runpy.run_module("src.interfaces.cli.main", run_name="__main__")
"""


def _isolated_environment(root: Path) -> dict[str, str]:
    home = root / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "PYTHONPATH": str(ROOT),
        # Explicit non-owner sample profile; never read the configured channel.
        "CHANNEL_PROFILE": str(ROOT / "config" / "channel.example.yaml"),
        "STORAGE_PATH": str(root / "storage"),
        "TEST_NETWORK_ATTEMPTS": str(root / "network-attempts.txt"),
        "PYTHONUTF8": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "SECRET_PROVIDER": "keyring",
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "AI_PROVIDER": "local",
        "AI_TEXT_PROVIDERS": "",
        "AI_VISION_PROVIDERS": "",
        "THUMBNAIL_IMAGE_PROVIDERS": "",
        "THUMBNAIL_REFINER": "",
        "THUMBNAIL_REMBG": "off",
        "CODEX_CLI_BIN": "codex-disabled-in-local-test",
        "CLAUDE_CLI_BIN": "claude-disabled-in-local-test",
        "ENABLE_WHISPER": "false",
        "AUTO_PUBLISH": "false",
        "VIDIQ_CREDITS": "0",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return env


def _run(root: Path, args: list[str], *, timeout: int = 240) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        cwd=root,
        env=_isolated_environment(root),
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    assert not (root / "network-attempts.txt").exists(), result.stdout + result.stderr
    return result


def _cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return _run(root, [sys.executable, "-c", NETWORK_GUARD + CLI_ENTRY, *args])


def _python(root: Path, script: str) -> subprocess.CompletedProcess[str]:
    return _run(root, [sys.executable, "-c", NETWORK_GUARD + script])


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _binary(name: str) -> str:
    path = shutil.which(name)
    assert path, f"Required real media binary missing: {name}"
    return path


def _assert_no_publication(root: Path, run_id: str) -> None:
    storage = root / "storage"
    state = json.loads((storage / "pipeline_runs" / run_id / "state.json").read_text())
    assert not state["approval"]["approved"]
    for step in (
        "APPROVED",
        "UPLOAD_PRIVATE",
        "VERIFY_PRIVATE",
        "APPLY_METADATA",
        "SET_THUMBNAIL",
        "WAIT_PROCESSING",
        "PUBLISH",
        "VERIFY_PUBLIC",
    ):
        assert state["steps"].get(step, {}).get("status", "PENDING") == "PENDING"
    assert not (storage / "publication" / "receipts").exists()


def test_native_render_quality_refusal_blocks_approval_and_upload(tmp_path):
    source = tmp_path / "laboratory-recording.mp4"
    media = _run(
        tmp_path,
        [
            _binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=cyan:s=1920x1080:r=12:d=4",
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
            str(source),
        ],
    )
    assert media.returncode == 0, media.stderr
    original = _digest(source)
    original_stat = source.stat()

    # A valid image with too many bytes for YouTube is an actual unsafe release
    # candidate. Use the owner-selected-file path; never change the gate score.
    thumbnail = tmp_path / "laboratory-oversized-thumbnail.png"
    Image.frombytes("RGB", (1280, 720), random.Random(0).randbytes(1280 * 720 * 3)).save(thumbnail)
    with Image.open(thumbnail) as decoded:
        decoded.verify()
    assert thumbnail.stat().st_size > 2 * 1024 * 1024
    thumbnail_hash = _digest(thumbnail)
    run_id = "local-quality-refusal"
    result = _cli(
        tmp_path,
        "publish-local",
        str(source),
        "--title",
        "Gravação de laboratório",
        "--game",
        "GENERAL",
        "--optimization-level",
        "MAX",
        "--skip-vidiq",
        "--final-privacy",
        "public",
        "--thumbnail",
        str(thumbnail),
        "--run-id",
        run_id,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "QUALITY_GATE failed" in output, output
    assert "THUMBNAIL_TOO_LARGE_FOR_YOUTUBE" in output, output

    state = json.loads((tmp_path / "storage" / "pipeline_runs" / run_id / "state.json").read_text())
    assert state["steps"]["RENDER"]["status"] == "DONE"
    assert state["steps"]["QUALITY_GATE"]["status"] == "FAILED"
    assert state["steps"].get("READY_FOR_REVIEW", {}).get("status", "PENDING") == "PENDING"
    assert state["outputs"]["research"]["vidiq"]["status"] == "SKIPPED"
    rendered = Path(state["outputs"]["rendered_file"])
    assert rendered.is_file() and rendered != source
    probe = _run(
        tmp_path,
        [_binary("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(rendered)],
    )
    assert probe.returncode == 0, probe.stderr
    streams = {item["codec_type"]: item for item in json.loads(probe.stdout)["streams"]}
    assert (streams["video"]["width"], streams["video"]["height"]) == (1920, 1080)
    assert "audio" in streams

    approval = _cli(tmp_path, "approve-run", run_id)
    assert approval.returncode != 0, approval.stdout + approval.stderr
    assert "Run is not READY_FOR_REVIEW" in approval.stderr
    _assert_no_publication(tmp_path, run_id)
    assert _digest(source) == original
    assert source.stat().st_mtime_ns == original_stat.st_mtime_ns
    assert _digest(thumbnail) == thumbnail_hash


def test_resume_rejects_missing_order_even_with_untrusted_ready_marker(tmp_path):
    run_id = "untrusted-ready-marker"
    # This is deliberately malformed persisted local state, not a release or
    # fabricated authorization. An untrusted READY marker cannot bypass Order.
    initialized = _python(
        tmp_path,
        """
from src.interfaces.cli.pipeline_commands import PipelineRunStore
store = PipelineRunStore("untrusted-ready-marker")
store.mark("READY_FOR_REVIEW", "DONE")
""",
    )
    assert initialized.returncode == 0, initialized.stdout + initialized.stderr
    resumed = _cli(tmp_path, "resume-run", run_id)
    assert resumed.returncode != 0, resumed.stdout + resumed.stderr
    assert "Remote publication requires --order-id" in resumed.stderr
    _assert_no_publication(tmp_path, run_id)


def test_vidiq_local_credit_guard_refuses_without_key_balance_or_approval(tmp_path):
    checked = _python(
        tmp_path,
        """
import asyncio
from pathlib import Path

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.vidiq.credit_guard import (
    CreditApprovalRequiredError, CreditBudgetGuard, CreditPolicy, InsufficientCreditsError,
)
from src.infrastructure.vidiq.credit_ledger import CreditLedger
from src.infrastructure.vidiq.settings import OAUTH_TOKENS_SECRET_KEY, VidIQSettings

assert not asyncio.run(get_secret_provider().exists(OAUTH_TOKENS_SECRET_KEY))
assert not VidIQSettings().allow_credit_usage
ledger = CreditLedger(Path("isolated-credit-ledger.json"))
initial = ledger.snapshot()
assert not ledger.can_spend(None)[0]

guard = CreditBudgetGuard(CreditPolicy(allow_credit_usage=False), persistent_ledger=ledger)
guard.initialize_run(balance=None)
try:
    guard.authorize("local-contract", 1.0)
except CreditApprovalRequiredError:
    pass
else:
    raise AssertionError("Unknown balance did not require authorization")

# A lab policy permits authorization but a zero real ledger balance still
# cannot cover a positive-cost call. No remote call or fake charge occurs.
zero_balance_guard = CreditBudgetGuard(
    CreditPolicy(allow_credit_usage=True), persistent_ledger=ledger,
)
zero_balance_guard.initialize_run(balance=0.0)
try:
    zero_balance_guard.authorize("local-contract", 1.0)
except InsufficientCreditsError:
    pass
else:
    raise AssertionError("Zero known balance allowed a paid tool")

assert ledger.snapshot() == initial
assert guard.spent == zero_balance_guard.spent == 0
assert not Path("isolated-credit-ledger.json").exists()
""",
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
