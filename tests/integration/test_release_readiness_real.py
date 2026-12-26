"""Local release/approval contracts with real bytes, no remote test doubles.

The media is generated laboratory geometry. The only channel identities and
orders are intentionally non-routable test records in an isolated local ledger.
No test proves a remote upload, promotion, readback or rollback.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.workflow.release import ReleaseBuilder
from src.application.workflow.spec_compiler import WorkflowSpecCompiler
from src.application.workflow.universal_contracts import ReleaseManifest
from src.domain.value_objects.owner_order import OwnerOrder

ROOT = Path(__file__).resolve().parents[2]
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


def _environment(root: Path) -> dict[str, str]:
    home = root / "home"
    home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "PYTHONPATH": str(ROOT),
        "STORAGE_PATH": str(root / "storage"),
        "CHANNEL_PROFILE": str(ROOT / "config/channel.example.yaml"),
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
        "YOUTUBE_EXPECTED_CHANNEL_ID": "LAB_ONLY_EXPECTED_CHANNEL",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return env


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _binary(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise AssertionError(f"Required real media binary unavailable: {name}")
    return path


def _run(root: Path, args: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        cwd=root,
        env=_environment(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if (root / "network-attempts.txt").exists():
        raise AssertionError("Unexpected network attempt in isolated release contract")
    return result


def _checked(root: Path, args: list[str]) -> str:
    result = _run(root, args)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return result.stdout


def _make_source_and_frame(root: Path) -> tuple[Path, Path, dict]:
    source = root / "laboratory-geometry.mp4"
    thumbnail = root / "frame-thumbnail.jpg"
    _checked(
        root,
        [
            _binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=1920x1080:r=12:d=4",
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
    _checked(
        root,
        [
            _binary("ffmpeg"),
            "-nostdin",
            "-v",
            "error",
            "-ss",
            "1",
            "-i",
            str(source),
            "-vf",
            "scale=1280:720",
            "-frames:v",
            "1",
            "-threads",
            "2",
            str(thumbnail),
        ],
    )
    probe = json.loads(
        _checked(
            root,
            [
                _binary("ffprobe"),
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(source),
            ],
        )
    )
    return source, thumbnail, probe


def _order(channel: str, target: str, *, issued_at: datetime | None = None) -> OwnerOrder:
    return OwnerOrder(
        channel_id=channel,
        target=target,
        operations=frozenset({"publish", "metadata", "thumbnail"}),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="low_cost",
        algorithm_versions={"laboratory": "1"},
        issued_at=issued_at or datetime.now(UTC),
    )


class ReleaseArtifactsAndLedgerTests(unittest.TestCase):
    def test_native_media_release_binds_each_real_artifact_and_local_order(self):
        with tempfile.TemporaryDirectory(prefix="release-artifacts-") as temp:
            root = Path(temp)
            source, thumbnail, probe = _make_source_and_frame(root)
            original = _digest(source)
            rendered = root / "rendered.mp4"
            _checked(
                root,
                [
                    _binary("ffmpeg"),
                    "-nostdin",
                    "-v",
                    "error",
                    "-ss",
                    "0.5",
                    "-i",
                    str(source),
                    "-t",
                    "2.5",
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
                    str(rendered),
                ],
            )
            render_probe = json.loads(
                _checked(
                    root,
                    [
                        _binary("ffprobe"),
                        "-v",
                        "error",
                        "-show_streams",
                        "-show_format",
                        "-of",
                        "json",
                        str(rendered),
                    ],
                )
            )
            streams = {item["codec_type"]: item for item in render_probe["streams"]}
            self.assertEqual((streams["video"]["width"], streams["video"]["height"]), (1920, 1080))
            self.assertIn("audio", streams)
            self.assertAlmostEqual(float(render_probe["format"]["duration"]), 2.5, delta=0.2)
            self.assertLess(thumbnail.stat().st_size, 2 * 1024 * 1024)
            self.assertEqual(_digest(source), original)

            metadata = root / "metadata.json"
            metadata.write_text(
                json.dumps(
                    {
                        "title": "Registro de geometria de laboratório",
                        "description": "Padrão geométrico e tom de referência gerados localmente.",
                        "tags": ["laboratório", "geometria"],
                        "privacy_status": "private",
                    }
                ),
                encoding="utf-8",
            )
            timeline = root / "timeline.json"
            timeline.write_text(
                json.dumps(
                    {
                        "source_interval_ms": [500, 3000],
                        "final_duration_ms": 2500,
                    }
                ),
                encoding="utf-8",
            )
            evidence = root / "evidence.json"
            evidence.write_text(
                json.dumps(
                    {
                        "source_sha256": original,
                        "source_probe": probe,
                        "render_probe": render_probe,
                        "kind": "laboratory_media",
                    }
                ),
                encoding="utf-8",
            )
            artifacts = {
                "video": str(rendered),
                "metadata": str(metadata),
                "thumbnail": str(thumbnail),
                "timeline": str(timeline),
                "evidence": str(evidence),
            }
            _, spec_hash = WorkflowSpecCompiler().compile(
                ROOT / "config/workflows/youtube_max_v1.yaml"
            )
            builder = ReleaseBuilder(spec_hash)
            release = builder.build(
                "local-release", artifacts, run_id="local-run", privacy_status="private"
            )
            self.assertTrue(builder.verify(release, artifacts))
            self.assertEqual(release.video_hash, _digest(rendered))
            self.assertEqual(release.thumbnail_hash, _digest(thumbnail))
            self.assertEqual(release.metadata_hash, _digest(metadata))
            self.assertEqual(release.timeline_hash, _digest(timeline))
            self.assertEqual(release.evidence_hash, _digest(evidence))
            self.assertEqual(release.artifact_paths, artifacts)

            # Mutate exactly one artifact at a time; every real hash must bind
            # its bytes, even if the same path still exists.
            for name, filename in artifacts.items():
                with self.subTest(artifact=name):
                    path = Path(filename)
                    original_bytes = path.read_bytes()
                    try:
                        path.write_bytes(original_bytes + b"\nLAB_TAMPER")
                        self.assertFalse(builder.verify(release, artifacts))
                    finally:
                        path.write_bytes(original_bytes)
                    self.assertTrue(builder.verify(release, artifacts))

            package = root / "release-manifest.json"
            package.write_text(release.model_dump_json(indent=2), encoding="utf-8")
            ledger = OrderLedger(root / "orders")
            auth = ledger.register(
                "local-order",
                _order("LAB_CHANNEL", "local-run"),
                package_path=str(package),
                payload_sha256=_digest(package),
            )
            record, package_text = ledger.load_package("local-order")
            self.assertEqual(record["payload_sha256"], _digest(package))
            self.assertEqual(package_text, package.read_text(encoding="utf-8"))
            self.assertEqual(
                ledger.check(
                    auth, channel_id="LAB_CHANNEL", operation="upload_private", target="local-run"
                )["order_id"],
                "local-order",
            )

            for channel, target, operation, reason in (
                ("WRONG_CHANNEL", "local-run", "upload_private", "authorizes channel"),
                ("LAB_CHANNEL", "wrong-run", "upload_private", "authorizes target"),
                ("LAB_CHANNEL", "local-run", "set_privacy", "does not authorize"),
            ):
                with self.subTest(reason=reason), self.assertRaisesRegex(OrderLedgerError, reason):
                    ledger.check(auth, channel_id=channel, operation=operation, target=target)

            expired = ledger.register(
                "expired-order",
                _order(
                    "LAB_CHANNEL", "expired-run", issued_at=datetime.now(UTC) - timedelta(hours=3)
                ),
                package_path=str(package),
                payload_sha256=_digest(package),
            )
            with self.assertRaisesRegex(OrderLedgerError, "order expired"):
                ledger.check(
                    expired,
                    channel_id="LAB_CHANNEL",
                    operation="upload_private",
                    target="expired-run",
                )

            original_package = package.read_bytes()
            try:
                package.write_bytes(original_package + b"\n")
                with self.assertRaisesRegex(OrderLedgerError, "changed since the order was issued"):
                    ledger.check(
                        auth,
                        channel_id="LAB_CHANNEL",
                        operation="upload_private",
                        target="local-run",
                    )
            finally:
                package.write_bytes(original_package)
            self.assertEqual(_digest(source), original)
            ledger.finalize("local-order")
            with self.assertRaisesRegex(OrderLedgerError, "already finalized"):
                ledger.check(
                    auth, channel_id="LAB_CHANNEL", operation="upload_private", target="local-run"
                )


class RealCliReleaseReadinessTests(unittest.TestCase):
    def test_max_preparation_review_and_fail_closed_order_boundary(self):
        """Golden LOCAL only. Candidate MAX SEO fix is required; never upload."""
        with tempfile.TemporaryDirectory(prefix="release-cli-") as temp:
            root = Path(temp)
            source, thumbnail, _ = _make_source_and_frame(root)
            source_hash = _digest(source)
            thumbnail_hash = _digest(thumbnail)
            run_id = "local-release-readiness"
            preparation = _run(
                root,
                [
                    sys.executable,
                    "-c",
                    NETWORK_GUARD + CLI_ENTRY,
                    "publish-local",
                    str(source),
                    "--title",
                    "Registro de laboratório de geometria",
                    "--game",
                    "GENERAL",
                    "--optimization-level",
                    "MAX",
                    "--skip-vidiq",
                    "--final-privacy",
                    "private",
                    "--thumbnail",
                    str(thumbnail),
                    "--run-id",
                    run_id,
                ],
            )
            self.assertEqual(preparation.returncode, 0, preparation.stdout + preparation.stderr)
            state_path = root / "storage" / "pipeline_runs" / run_id / "state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["steps"]["QUALITY_GATE"]["status"], "DONE")
            self.assertEqual(state["steps"]["READY_FOR_REVIEW"]["status"], "DONE")
            self.assertFalse(state["approval"]["approved"])
            self.assertEqual(str(state["final_privacy"]).casefold(), "private")
            outputs = state["outputs"]
            self.assertEqual(Path(outputs["thumbnail_winner"]).resolve(), thumbnail.resolve())
            self.assertEqual(_digest(thumbnail), thumbnail_hash)
            self.assertEqual(_digest(source), source_hash)
            self.assertEqual(outputs["quality_gate"]["status"], "PASS")
            self.assertEqual(outputs["quality_gate"]["hard_problems"], [])
            self.assertEqual(outputs["research"]["vidiq"]["status"], "SKIPPED")
            self.assertTrue(
                (root / "storage" / "pipeline_runs" / run_id / "READY_FOR_REVIEW.md").is_file()
            )
            release_path = Path(outputs["release_manifest_path"])
            release = ReleaseManifest.model_validate_json(release_path.read_text(encoding="utf-8"))
            self.assertTrue(
                ReleaseBuilder(release.spec_hash).verify(release, outputs["release_artifacts"])
            )
            self.assertEqual(release.run_id, run_id)
            self.assertEqual(release.thumbnail_hash, thumbnail_hash)
            rendered = Path(outputs["rendered_file"])
            self.assertEqual(release.video_hash, _digest(rendered))
            probe = json.loads(
                _checked(
                    root,
                    [
                        _binary("ffprobe"),
                        "-v",
                        "error",
                        "-show_streams",
                        "-of",
                        "json",
                        str(rendered),
                    ],
                )
            )
            streams = {item["codec_type"]: item for item in probe["streams"]}
            self.assertEqual((streams["video"]["width"], streams["video"]["height"]), (1920, 1080))
            self.assertIn("audio", streams)

            # Exercise actual click commands with one process. All subprocess
            # state and credentials are isolated; no valid remote order is ever
            # created. Each refused operation must fail for its precise reason.
            review_script = """
from pathlib import Path
from click.testing import CliRunner
from datetime import UTC, datetime
import asyncio
import hashlib
import json

from src.application.graphs.nodes.vod_nodes import (
    node_prepare_all, node_quality_gate, node_ready_for_review,
)
from src.application.graphs.vod_contract import PrepareOptions
from src.application.services.authority.order_ledger import OrderLedger
from src.domain.value_objects.owner_order import OwnerOrder
from src.interfaces.cli.pipeline_commands import (
    PipelineRunStore, _build_vod_prepare_state, approve_run, resume_run,
)

run_id = "local-release-readiness"
runner = CliRunner()
store = PipelineRunStore(run_id)
inputs = store.state["prepare_inputs"]
checkpoint = _build_vod_prepare_state(PrepareOptions(
    run_id=run_id,
    source_path=inputs["source_path"],
    final_privacy="private",
    optimization_level="MAX",
    game="GENERAL",
    title=inputs["title"],
    skip_vidiq=True,
    thumbnail_path=inputs["thumbnail_path"],
))
async def check_read_only_replay():
    current = PipelineRunStore(run_id)
    state_bytes = current.path.read_bytes()
    artifact_paths = [Path(current.get("rendered_file")), Path(current.get("thumbnail_winner")),
                      Path(current.get("release_manifest_path"))]
    fingerprints = [(path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
                    for path in artifact_paths]
    for _ in range(2):
        for node in (node_prepare_all, node_quality_gate, node_ready_for_review):
            result = await node(checkpoint)
            assert not result.get("blockers"), result
            assert result["audit"][0]["event"] == "DONE", result
    assert current.path.read_bytes() == state_bytes
    assert [(path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            for path in artifact_paths] == fingerprints

# Actual preparation above created the evidence: replay exclusively validates
# these artifacts before or after local approval, without starting work again.
asyncio.run(check_read_only_replay())
def require_refusal(command, args, reason):
    result = runner.invoke(command, args)
    assert result.exit_code != 0 and reason in result.output, result.output

require_refusal(resume_run, [run_id, "--order-id", "missing-order"],
                "locally approved")

approved = runner.invoke(approve_run, [run_id, "--approved-by", "laboratory-review"])
assert approved.exit_code == 0, approved.output
store = PipelineRunStore(run_id)
assert store.state["approval"]["approved"] is True
assert store.state["approval"]["manifest_sha256"] == store.get("publication_manifest_sha256")
assert store.state["approval"]["release_id"] == store.get("release_id")
asyncio.run(check_read_only_replay())

require_refusal(resume_run, [run_id], "requires --order-id")
require_refusal(resume_run, [run_id, "--order-id", "missing-order"], "order not found")

manifest = Path(store.get("release_manifest_path"))
ledger = OrderLedger()
def register_wrong(order_id, channel, target, package):
    ledger.register(order_id, OwnerOrder(
        channel_id=channel, target=target,
        operations=frozenset({"publish", "metadata", "thumbnail"}),
        selection_policy="all_strong", schedule_slots=(),
        cost_policy="low_cost", algorithm_versions={"laboratory": "1"},
        issued_at=datetime.now(UTC),
    ), package_path=str(package), payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest())

register_wrong("wrong-target", "LAB_ONLY_EXPECTED_CHANNEL", "another-run", manifest)
require_refusal(resume_run, [run_id, "--order-id", "wrong-target"],
                "OwnerOrder destination must match this run")
register_wrong("wrong-channel", "LAB_ONLY_WRONG_CHANNEL", run_id, manifest)
require_refusal(resume_run, [run_id, "--order-id", "wrong-channel"],
                "OwnerOrder channel does not match")
other_package = manifest.with_name("not-this-release.json")
other_package.write_bytes(manifest.read_bytes())
register_wrong("wrong-package", "LAB_ONLY_EXPECTED_CHANNEL", run_id, other_package)
require_refusal(resume_run, [run_id, "--order-id", "wrong-package"],
                "OwnerOrder package must be this run")

state_bytes = store.path.read_bytes()
try:
    store.put("final_title", "Changed after local review")
    require_refusal(resume_run, [run_id, "--order-id", "wrong-package"],
                    "READY_FOR_REVIEW publication manifest is absent or changed")
finally:
    store.path.write_bytes(state_bytes)
render = Path(PipelineRunStore(run_id).get("rendered_file"))
render_bytes = render.read_bytes()
try:
    render.write_bytes(render_bytes + b"LAB_TAMPER")
    for node in (node_prepare_all, node_ready_for_review):
        blocked = asyncio.run(node(checkpoint))
        assert blocked["blockers"] == ["Immutable release artifacts changed after review"], blocked
        assert blocked["audit"][0]["event"] == "BLOCKED"
    assert store.path.read_bytes() == state_bytes
    require_refusal(resume_run, [run_id, "--order-id", "wrong-package"],
                    "Immutable release artifacts changed after review")
finally:
    render.write_bytes(render_bytes)
"""
            reviewed = _run(root, [sys.executable, "-c", NETWORK_GUARD + review_script])
            self.assertEqual(reviewed.returncode, 0, reviewed.stdout + reviewed.stderr)
            final_state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertTrue(final_state["approval"]["approved"])
            for step in (
                "UPLOAD_PRIVATE",
                "VERIFY_PRIVATE",
                "APPLY_METADATA",
                "SET_THUMBNAIL",
                "WAIT_PROCESSING",
                "PUBLISH",
                "VERIFY_PUBLIC",
            ):
                self.assertEqual(
                    final_state["steps"].get(step, {}).get("status", "PENDING"), "PENDING"
                )
            self.assertFalse((root / "storage" / "publication" / "receipts").exists())
            self.assertEqual(_digest(source), source_hash)
            self.assertEqual(_digest(thumbnail), thumbnail_hash)
