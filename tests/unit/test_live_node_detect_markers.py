"""T05 — node_detect_markers: manual override wins, zero-detection never
crashes the graph, successful detection writes a real markers.json that the
real pipeline.analyze() accepts.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.application.graphs.nodes import live_nodes
from src.application.graphs.nodes.live_nodes import node_detect_markers
from src.application.graphs.state import RunState
from src.application.ports.ai_provider import KeyMoment, VideoAnalysisResult
from src.domain.value_objects.timestamp import Timestamp
from src.infrastructure.video.ffmpeg_processor import FrameSample

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import _pipeline, _source  # noqa: E402

pytestmark = pytest.mark.unit


def _state(pipeline, source_path: Path) -> RunState:
    return {
        "live_id": pipeline.live_id,
        "source_path": str(source_path.resolve()),
        "workspace": str(pipeline.workspace),
    }  # type: ignore[typeddict-item]


class _FakeExtractor:
    def __init__(self, samples: list[FrameSample]) -> None:
        self._samples = samples

    def extract_frames(self, input_file, output_dir, max_frames=40, video_duration=None):
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        for sample in self._samples:
            Path(sample.path).write_bytes(b"sample-frame")
        return self._samples, 15.0

    def extract_audio(self, input_file, output_file, output_format="wav"):
        Path(output_file).parent.mkdir(parents=True, exist_ok=True)
        Path(output_file).write_bytes(b"fake-audio")
        return output_file


class _FakeTranscriber:
    class _Result:
        full_text = "algum texto transcrito"

    def transcribe(self, audio_path: str):
        return self._Result()


class _FakeAiProvider:
    def __init__(self, key_moments: list[KeyMoment]) -> None:
        self._key_moments = key_moments

    async def analyze_video(self, transcript, metadata, frames_analysis=None):
        if metadata.get("shorts_clip_review"):
            return VideoAnalysisResult(
                key_moments=[],
                pacing_issues=[],
                engagement_score=0.5,
                recommendations=[],
                scenes=[
                    {
                        "event_type": "elimination",
                        "factual_summary": "eliminou o atirador",
                        "standalone": True,
                        "no_idle_over_2_seconds": True,
                        "enemy_visible": True,
                        "scores": dict.fromkeys(
                            (
                                "clarity",
                                "hook_strength",
                                "risk",
                                "progression",
                                "payoff",
                                "final_legibility",
                            ),
                            5,
                        ),
                        "beats": {
                            "hook": {
                                "timestamp_seconds": 20,
                                "description": "Atirador entra no quadro",
                            },
                            "escalation": {"timestamp_seconds": 21, "description": "Atirador mira"},
                            "climax": {"timestamp_seconds": 22, "description": "Disparo visível"},
                            "payoff": {"timestamp_seconds": 23, "description": "Atirador cai"},
                        },
                    }
                ],
            )
        return VideoAnalysisResult(
            key_moments=self._key_moments,
            pacing_issues=[],
            engagement_score=0.5,
            recommendations=[],
        )


def _patch_factories(
    monkeypatch: pytest.MonkeyPatch,
    *,
    samples: list[FrameSample],
    key_moments: list[KeyMoment],
    runner,
) -> None:
    monkeypatch.setattr(live_nodes, "_make_frame_extractor", lambda: _FakeExtractor(samples))
    monkeypatch.setattr(live_nodes, "_make_transcriber", lambda: _FakeTranscriber())
    monkeypatch.setattr(live_nodes, "_make_ai_provider", lambda: _FakeAiProvider(key_moments))
    monkeypatch.setattr(live_nodes, "_make_frame_runner", lambda: runner)


def _fake_subprocess_runner(command, **_kwargs):
    import subprocess

    Path(command[-1]).write_bytes(b"detected-frame")
    return subprocess.CompletedProcess(command, 0, "", "")


def test_manual_markers_json_wins_and_detection_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)
    (pipeline.workspace / "markers.json").write_text(json.dumps({"markers": [{"manual": True}]}))

    calls = []
    monkeypatch.setattr(
        live_nodes, "_make_frame_extractor", lambda: calls.append("called") or _FakeExtractor([])
    )

    result = asyncio.run(node_detect_markers(_state(pipeline, source_path)))

    assert result == {}
    assert not calls, "detection must never run when markers.json already exists"
    assert json.loads((pipeline.workspace / "markers.json").read_text()) == {
        "markers": [{"manual": True}]
    }


def test_zero_detected_markers_does_not_write_markers_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)

    _patch_factories(
        monkeypatch,
        samples=[FrameSample(path=str(tmp_path / "s1.jpg"), timestamp_seconds=10.0)],
        key_moments=[],  # nothing detected
        runner=_fake_subprocess_runner,
    )

    result = asyncio.run(node_detect_markers(_state(pipeline, source_path)))

    assert result == {"detected_marker_count": 0}
    assert not (pipeline.workspace / "markers.json").exists()


def test_successful_detection_writes_real_markers_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)

    frame_path = tmp_path / "s1.jpg"
    _patch_factories(
        monkeypatch,
        samples=[FrameSample(path=str(frame_path), timestamp_seconds=20.0)],
        key_moments=[KeyMoment(Timestamp(20_000), "ACTION", "eliminou o atirador", confidence=0.9)],
        runner=_fake_subprocess_runner,
    )

    result = asyncio.run(node_detect_markers(_state(pipeline, source_path)))

    assert result == {"detected_marker_count": 1}
    markers_doc = json.loads((pipeline.workspace / "markers.json").read_text())
    assert len(markers_doc["markers"]) == 1
    assert markers_doc["markers"][0]["factual_summary"] == "eliminou o atirador"

    # The real proof: node_analyze (via pipeline.analyze) accepts it unmodified.
    from test_live_shorts_pipeline import _research

    review_template = pipeline.analyze(
        markers_doc, research_evidence=_research(captured_at=datetime.now(UTC).isoformat())
    )
    assert review_template["candidates"][0]["eligible"] is True
