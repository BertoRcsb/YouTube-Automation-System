"""CLI coverage for the local-only live-to-Shorts pipeline."""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click
import pytest
from click.testing import CliRunner

from src.application.services.live_shorts_pipeline import LiveShortsPipeline
from src.application.services.shorts_renderer import ShortsRenderer
from src.infrastructure.video.ffprobe import VideoProbeResult
from src.interfaces.cli import live_shorts_commands as commands

pytestmark = pytest.mark.unit


@click.group()
def local_cli() -> None:
    """Test-only command root."""


commands.register(local_cli)


def _probe(
    *, width: int = 1920, height: int = 1080, fps: float = 60.0, duration: float = 180.0
) -> VideoProbeResult:
    return VideoProbeResult(
        duration_seconds=duration,
        width=width,
        height=height,
        fps=fps,
        codec_video="h264",
        codec_audio="aac",
        bitrate_kbps=8000,
        has_audio=True,
    )


def _install_pipeline_factory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    probe: VideoProbeResult | None = None,
) -> Path:
    storage_root = tmp_path / "storage" / "live_capture"
    probe_result = probe or _probe()

    def factory(live_id: str) -> LiveShortsPipeline:
        return LiveShortsPipeline(
            live_id,
            storage_root=storage_root,
            probe_video=lambda _path: probe_result,
            now=lambda: datetime(2026, 11, 2, 12, 0, tzinfo=UTC),
        )

    monkeypatch.setattr(commands, "_make_pipeline", factory)
    return storage_root


def _write_json(path: Path, value: Any) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def _research() -> dict[str, Any]:
    return {
        "captured_at": "2026-11-02T12:00:00-03:00",
        "sources": [
            {
                "id": "youtube-official-search",
                "kind": "official_documentation",
                "status": "AVAILABLE",
                "url": "https://support.google.com/youtube/answer/11914225",
                "observations": ["Search considers metadata relevance and whether viewers watch."],
            }
        ],
        "verified_keywords": [
            {
                "term": "Arma Reforger combate",
                "evidence_ids": ["research:youtube-official-search"],
            }
        ],
    }


def _markers(tmp_path: Path) -> list[dict[str, Any]]:
    raw = [
        {
            "start": 10,
            "end": 30,
            "event_type": "intense_combat",
            "factual_summary": "Inimigo avança e a equipe vence o confronto",
            "enemy_visible": True,
            "threat": True,
            "payoff": True,
            "humor": False,
        },
        {
            "start": 45,
            "end": 64,
            "event_type": "team_humor",
            "factual_summary": "Equipe ri depois de errar a entrada",
            "enemy_visible": False,
            "threat": False,
            "payoff": True,
            "humor": True,
        },
    ]
    result: list[dict[str, Any]] = []
    for index, marker in enumerate(raw):
        beats = []
        for beat_type, offset in zip(
            ("hook", "escalation", "climax", "payoff"), (0.5, 4.0, 10.0, 18.0), strict=False
        ):
            frame = tmp_path / f"cli-{index}-{beat_type}.jpg"
            frame.write_bytes(f"{index}:{beat_type}".encode())
            beats.append(
                {
                    "type": beat_type,
                    "timestamp": marker["start"] + offset,
                    "observed_description": f"{beat_type} confirmado",
                    "frame_path": str(frame),
                    "frame_sha256": hashlib.sha256(frame.read_bytes()).hexdigest(),
                }
            )
        result.append(
            {
                **marker,
                "visual_beats": beats,
                "event_rubric": {
                    "category": (
                        "funny_failure_with_consequence"
                        if marker["humor"]
                        else "ambush_kill_or_near_death"
                    ),
                    "scores": {
                        "clarity": 4,
                        "hook_strength": 4,
                        "risk": 4,
                        "progression": 4,
                        "payoff": 4,
                        "final_legibility": 4,
                    },
                    "total": 24,
                    "hard_gates": {
                        "event_by_1_5_seconds": True,
                        "no_idle_over_2_seconds": True,
                        "visual_evidence_complete": True,
                    },
                    "rejection_reasons": [],
                },
            }
        )
    return result


def _prepare_and_analyze(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    probe: VideoProbeResult | None = None,
) -> tuple[Path, Path, list[dict[str, Any]]]:
    storage_root = _install_pipeline_factory(monkeypatch, tmp_path, probe)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"native-live-source")
    research = _write_json(tmp_path / "research.json", _research())
    runner = CliRunner()
    prepared = runner.invoke(
        local_cli,
        ["live-shorts", "prepare", "live-001", str(source), "--research", str(research)],
    )
    assert prepared.exit_code == 0, prepared.output
    markers = _write_json(
        tmp_path / "markers.json", {"schema_version": 2, "markers": _markers(tmp_path)}
    )
    analyzed = runner.invoke(
        local_cli,
        ["live-shorts", "analyze", "live-001", "--markers", str(markers)],
    )
    assert analyzed.exit_code == 0, analyzed.output
    workspace = storage_root / "live-001" / "shorts_pipeline"
    candidates = json.loads((workspace / "candidates.json").read_text(encoding="utf-8"))[
        "candidates"
    ]
    return source, workspace, candidates


def _package(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    first, second = candidates
    return {
        "reviews": [
            {
                "candidate_id": first["candidate_id"],
                "approved": True,
                "visual_reviewed": True,
                "visual_notes": "Inimigo, progressão e desfecho conferidos quadro a quadro.",
                "first_frame_hook_verified": True,
                "critical_hud_clear": True,
                "native_audio_clear": True,
            },
            {
                "candidate_id": second["candidate_id"],
                "approved": False,
                "visual_reviewed": True,
                "visual_notes": "Reserva não aprovada.",
            },
        ],
        "metadata": [
            {
                "candidate_id": first["candidate_id"],
                "hook_text": "CONTATO!",
                "cta": "Comente o que você faria e venha para o servidor J4CKASS.",
            },
            {"candidate_id": second["candidate_id"], "cta": "Inscreva-se no canal."},
        ],
    }


def test_prepare_registers_research_and_preserves_marker_template(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    storage_root = _install_pipeline_factory(monkeypatch, tmp_path)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"native-live-source")
    research = _write_json(tmp_path / "research.json", _research())
    args = ["live-shorts", "prepare", "live-001", str(source), "--research", str(research)]

    first = CliRunner().invoke(local_cli, args)

    assert first.exit_code == 0, first.output
    payload = json.loads(first.output)
    assert payload["state"] == "CAPTURED"
    assert payload["remote_writes"] == 0
    assert payload["markers_template_created"] is True
    template_path = Path(payload["markers_template"])
    template = json.loads(template_path.read_text(encoding="utf-8"))
    assert template["markers"] == []
    assert "example_only_do_not_analyze_as_fact" in template
    template["operator_note"] = "preserve-me"
    _write_json(template_path, template)

    second = CliRunner().invoke(local_cli, args)

    assert second.exit_code == 0, second.output
    assert json.loads(second.output)["markers_template_created"] is False
    assert json.loads(template_path.read_text(encoding="utf-8"))["operator_note"] == "preserve-me"
    workspace = storage_root / "live-001" / "shorts_pipeline"
    assert (workspace / "research_evidence.json").is_file()


def test_prepare_rejects_ambiguous_duplicate_json_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_pipeline_factory(monkeypatch, tmp_path)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"video")
    research = tmp_path / "research.json"
    research.write_text('{"captured_at":"a","captured_at":"b"}', encoding="utf-8")

    result = CliRunner().invoke(
        local_cli,
        ["live-shorts", "prepare", "live-001", str(source), "--research", str(research)],
    )

    assert result.exit_code != 0
    assert "duplicate JSON key" in result.output


def test_analyze_reports_candidates_and_local_review_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _source, workspace, candidates = _prepare_and_analyze(monkeypatch, tmp_path)

    state = json.loads((workspace / "pipeline_state.json").read_text(encoding="utf-8"))
    assert state["current_state"] == "REVIEW_REQUIRED"
    assert len(candidates) == 2
    status = CliRunner().invoke(local_cli, ["live-shorts", "status", "live-001"])
    assert status.exit_code == 0, status.output
    payload = json.loads(status.output)
    assert payload["state"] == "REVIEW_REQUIRED"
    assert payload["candidate_count"] == 2
    assert payload["eligible_count"] == 2
    assert payload["remote_writes"] == 0


def test_analyze_rejects_markers_without_schema_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """analyze must reject raw/un-evidenced markers (T3): only the output of
    `live-shorts evidence` (schema_version >= 2) may reach analyze."""
    _install_pipeline_factory(monkeypatch, tmp_path)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"native-live-source")
    research = _write_json(tmp_path / "research.json", _research())
    runner = CliRunner()
    prepared = runner.invoke(
        local_cli,
        ["live-shorts", "prepare", "live-001", str(source), "--research", str(research)],
    )
    assert prepared.exit_code == 0, prepared.output

    # Deliberately NOT wrapped with schema_version>=2, as if fed straight
    # from raw detection output or a hand-authored file.
    raw_markers = _write_json(tmp_path / "raw-markers.json", {"markers": _markers(tmp_path)})

    result = runner.invoke(
        local_cli,
        ["live-shorts", "analyze", "live-001", "--markers", str(raw_markers)],
    )

    assert result.exit_code != 0
    assert "schema_version" in result.output
    assert "evidence" in result.output


def test_analyze_rejects_markers_missing_per_beat_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Even with schema_version>=2, a marker whose visual_beats are missing
    frame_path/frame_sha256 must be rejected before reaching analyze()."""
    _install_pipeline_factory(monkeypatch, tmp_path)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"native-live-source")
    research = _write_json(tmp_path / "research.json", _research())
    runner = CliRunner()
    prepared = runner.invoke(
        local_cli,
        ["live-shorts", "prepare", "live-001", str(source), "--research", str(research)],
    )
    assert prepared.exit_code == 0, prepared.output

    markers = _markers(tmp_path)
    del markers[0]["visual_beats"][0]["frame_sha256"]
    broken = _write_json(
        tmp_path / "broken-markers.json", {"schema_version": 2, "markers": markers}
    )

    result = runner.invoke(
        local_cli,
        ["live-shorts", "analyze", "live-001", "--markers", str(broken)],
    )

    assert result.exit_code != 0
    assert "frame_path/frame_sha256" in result.output


def test_collect_runs_evidence_before_analyze(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`collect` must run the real evidence step (T2) between detection and
    analyze(), never feeding raw detection output straight into analyze()."""
    from PIL import Image

    _install_pipeline_factory(monkeypatch, tmp_path)
    source = tmp_path / "live.mp4"
    source.write_bytes(b"native-live-source")

    pipeline = commands._make_pipeline("live-001")
    pipeline.capture(source)

    # Pre-seed markers.json so node_detect_markers (called inside `collect`)
    # is a no-op, matching its own documented contract ("manual authoring
    # always wins"). Scores are deliberately weak so the candidates end up
    # ineligible and `collect` takes its reporting branch instead of
    # invoking the full v3 build/render chain (out of scope here).
    weak_markers = []
    for marker in _markers(tmp_path):
        weak = dict(marker)
        weak["event_rubric"] = {
            **marker["event_rubric"],
            "scores": dict.fromkeys(marker["event_rubric"]["scores"], 2),
            "total": 12,
        }
        weak_markers.append(weak)
    _write_json(pipeline.workspace / "markers.json", {"markers": weak_markers})

    def _image_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        output = Path(command[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1920, 1080), (16, 32, 64)).save(output)
        return subprocess.CompletedProcess(command, 0, "", "")

    from src.application.services.shorts_visual_evidence import ShortsVisualEvidence

    monkeypatch.setattr(
        commands, "_make_visual_evidence", lambda: ShortsVisualEvidence(runner=_image_runner)
    )

    result = CliRunner().invoke(local_cli, ["live-shorts", "collect", "live-001", str(source)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["eligible_count"] == 0

    evidenced_path = pipeline.workspace / "markers.evidenced.v2.json"
    assert evidenced_path.is_file(), "collect must run the evidence step before analyze"
    evidenced = json.loads(evidenced_path.read_text(encoding="utf-8"))
    assert evidenced["schema_version"] == 2
    assert Path(evidenced["storyboard_path"]).is_file()

    candidates_doc = json.loads(
        (pipeline.workspace / "candidates.json").read_text(encoding="utf-8")
    )
    for candidate in candidates_doc["candidates"]:
        for beat in candidate["visual_beats"]:
            assert "visual_evidence" in beat["frame_path"], (
                "analyze() must receive the re-evidenced frames from the evidence "
                "step, not the raw markers' original beats"
            )


def test_render_defaults_to_dry_run_and_skips_unapproved_items(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _source, workspace, candidates = _prepare_and_analyze(monkeypatch, tmp_path)
    package = _write_json(tmp_path / "package.json", _package(candidates))
    monkeypatch.setattr(
        commands,
        "_make_renderer",
        lambda: ShortsRenderer(probe=lambda _path: _probe()),
    )

    result = CliRunner().invoke(
        local_cli,
        ["live-shorts", "render", "live-001", "--package", str(package)],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "DRY_RUN"
    assert payload["dry_run"] is True
    assert payload["rendered_count"] == 1
    assert payload["render_qc"] is None
    assert payload["remote_writes"] == 0
    assert len(list((workspace / "renders").glob("*.manifest.json"))) == 1
    assert not list((workspace / "renders").glob("*.mp4"))


def test_channel_render_rejects_center_crop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _source, _workspace, candidates = _prepare_and_analyze(monkeypatch, tmp_path)
    document = _package(candidates)
    document["metadata"][0]["layout_mode"] = "center_crop"
    package = _write_json(tmp_path / "center-crop.json", document)

    result = CliRunner().invoke(
        local_cli,
        ["live-shorts", "render", "live-001", "--package", str(package)],
    )

    assert result.exit_code != 0
    assert "requires layout_mode=honest_graphic" in result.output


def test_render_execute_generates_truthful_hash_probe_and_qc(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source, _workspace, candidates = _prepare_and_analyze(monkeypatch, tmp_path)
    package = _write_json(tmp_path / "package.json", _package(candidates))

    def probe(path: str) -> VideoProbeResult:
        if Path(path).resolve() == source.resolve():
            return _probe()
        return _probe(width=1080, height=1920, duration=20.0)

    def runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        Path(command[-1]).write_bytes(b"rendered-short")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(
        commands,
        "_make_renderer",
        lambda: ShortsRenderer(runner=runner, probe=probe),
    )

    result = CliRunner().invoke(
        local_cli,
        [
            "live-shorts",
            "render",
            "live-001",
            "--package",
            str(package),
            "--execute",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "RENDERED_LOCAL"
    qc_document = json.loads(Path(payload["render_qc"]).read_text(encoding="utf-8"))
    assert qc_document["remote_writes"] == 0
    assert len(qc_document["render_qc"]) == 1
    qc = qc_document["render_qc"][0]
    assert qc["upscaled"] is False
    assert qc["width"] == 1080
    assert qc["height"] == 1920
    assert qc["fps"] == 60.0
    assert qc["has_audio"] is True
    assert qc["first_frame_hook_verified"] is True
    assert qc["critical_hud_clear"] is True
    assert qc["native_audio_clear"] is True
    assert len(qc["source_sha256"]) == 64
    assert len(qc["render_sha256"]) == 64


def test_render_execute_keeps_native_720p_canvas_without_upscale(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source, _workspace, candidates = _prepare_and_analyze(
        monkeypatch,
        tmp_path,
        probe=_probe(width=1280, height=720),
    )
    package = _write_json(tmp_path / "package.json", _package(candidates))

    def probe(path: str) -> VideoProbeResult:
        if Path(path).resolve() == source.resolve():
            return _probe(width=1280, height=720)
        return _probe(width=720, height=1280, duration=20.0)

    def runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        Path(command[-1]).write_bytes(b"native-720-short")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(
        commands,
        "_make_renderer",
        lambda: ShortsRenderer(runner=runner, probe=probe),
    )

    result = CliRunner().invoke(
        local_cli,
        [
            "live-shorts",
            "render",
            "live-001",
            "--package",
            str(package),
            "--execute",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    qc = json.loads(Path(payload["render_qc"]).read_text(encoding="utf-8"))["render_qc"][0]
    assert (qc["width"], qc["height"]) == (720, 1280)
    assert qc["upscaled"] is False


def test_finalize_passes_separate_package_collections_to_pipeline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, Any] = {}

    class FakePipeline:
        workspace = tmp_path / "workspace"

        def build_ready_for_review(self, **kwargs: Any) -> dict[str, Any]:
            captured.update(kwargs)
            return {
                "status": "READY_FOR_REVIEW",
                "approved_count": 1,
                "remote_writes_performed": False,
            }

    monkeypatch.setattr(commands, "_make_pipeline", lambda _live_id: FakePipeline())
    package = _write_json(
        tmp_path / "package.json",
        {
            "reviews": [{"candidate_id": "short-a", "approved": True}],
            "metadata": [{"candidate_id": "short-a", "title": "Title"}],
        },
    )
    render_qc = _write_json(
        tmp_path / "qc.json",
        {"render_qc": [{"candidate_id": "short-a", "passed": True}]},
    )
    research = _write_json(tmp_path / "research.json", _research())
    licenses = _write_json(tmp_path / "licenses.json", {"tracks": []})

    result = CliRunner().invoke(
        local_cli,
        [
            "live-shorts",
            "finalize",
            "live-001",
            "--package",
            str(package),
            "--render-qc",
            str(render_qc),
            "--research",
            str(research),
            "--music-licenses",
            str(licenses),
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "READY_FOR_REVIEW"
    assert payload["publication_authorized"] is False
    assert payload["remote_writes"] == 0
    assert captured["reviews"][0]["candidate_id"] == "short-a"
    assert captured["metadata"][0]["candidate_id"] == "short-a"
    assert captured["render_qc"]["render_qc"][0]["candidate_id"] == "short-a"
    assert captured["research_evidence"] == _research()
    assert captured["music_license_manifest"] == {"tracks": []}


def test_data_catalog_prints_complete_searchable_contract(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.yaml"
    catalog.write_text(
        "version: 1\nsources:\n  source_media:\n    fields: [width, height, fps]\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        local_cli,
        ["live-shorts", "data-catalog", "--path", str(catalog)],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["source_count"] == 1
    assert payload["catalog"]["sources"]["source_media"]["fields"] == [
        "width",
        "height",
        "fps",
    ]
    assert payload["remote_writes"] == 0


def _schedule_plan_fixture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, channel_id: str
) -> tuple[Path, Path]:
    """Common setup for schedule-plan's channel-identity gate (T5): an
    always-experimental window (so the gate under test is reached
    deterministically regardless of the real wall-clock date) and a minimal
    READY_FOR_REVIEW report with one approved candidate."""
    from datetime import date as _date

    monkeypatch.setattr(commands, "FIRST_DAY", _date(2020, 1, 1))
    monkeypatch.setattr(commands, "END_DAY", _date(2099, 1, 1))
    _install_pipeline_factory(monkeypatch, tmp_path)
    pipeline = commands._make_pipeline("live-001")
    pipeline.workspace.mkdir(parents=True, exist_ok=True)
    _write_json(
        pipeline.workspace / "ready_for_review.json",
        {
            "status": "READY_FOR_REVIEW",
            "approved_candidates": [{"candidate_id": "short-1"}],
        },
    )
    snapshot = _write_json(
        tmp_path / "snapshot.json",
        {
            "observed_at": datetime.now(UTC).isoformat(),
            "channel_id": channel_id,
            "recent_uploads": [],
        },
    )
    return pipeline.workspace, snapshot


def test_schedule_plan_fails_closed_when_expected_channel_id_is_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T5: the channel-identity check must never be silently skipped when
    YOUTUBE_EXPECTED_CHANNEL_ID is unset -- it must fail closed instead."""
    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)
    _workspace, snapshot = _schedule_plan_fixture(
        monkeypatch, tmp_path, channel_id="UC6nfEaEIdeBvJzt_jTfE0Dw"
    )

    result = CliRunner().invoke(
        local_cli,
        [
            "live-shorts",
            "schedule-plan",
            "live-001",
            "--slot",
            "11:00",
            "--channel-snapshot",
            str(snapshot),
        ],
    )

    assert result.exit_code != 0
    assert "YOUTUBE_EXPECTED_CHANNEL_ID" in result.output


def test_schedule_plan_rejects_snapshot_from_a_different_channel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", "UC6nfEaEIdeBvJzt_jTfE0Dw")
    _workspace, snapshot = _schedule_plan_fixture(
        monkeypatch, tmp_path, channel_id="UCsomeoneelse000000000000"
    )

    result = CliRunner().invoke(
        local_cli,
        [
            "live-shorts",
            "schedule-plan",
            "live-001",
            "--slot",
            "11:00",
            "--channel-snapshot",
            str(snapshot),
        ],
    )

    assert result.exit_code != 0
    assert "does not match YOUTUBE_EXPECTED_CHANNEL_ID" in result.output
