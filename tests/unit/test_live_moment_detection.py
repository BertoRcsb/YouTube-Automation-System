"""T05 — automatic, evidence-grounded candidate marker detection.

Proves: (1) ungrounded/low-confidence AI moments are dropped, never guessed;
(2) every produced marker carries real frame files with real hashes; (3) a
generated marker round-trips through LiveShortsPipeline.analyze() exactly
like a hand-authored one — the pipeline's independent frame-hash
re-verification is the real proof that nothing here is fabricated.
"""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import pytest

from src.application.ports.ai_provider import KeyMoment, ValueSignal, VideoAnalysisResult
from src.application.services.live_moment_detection import (
    GroundedFrame,
    MomentGroundingError,
    build_candidate_marker,
    detect_candidate_markers,
    extract_frame_at,
    ground_key_moments,
)
from src.domain.value_objects.timestamp import Timestamp

import sys

sys.path.insert(0, str(Path(__file__).parent))
from test_live_shorts_pipeline import _pipeline, _source, _research  # noqa: E402

pytestmark = pytest.mark.unit


def _fake_runner_writing_bytes(label: bytes = b"frame-bytes"):
    def runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess:
        Path(command[-1]).write_bytes(label + command[-1].encode()[-8:])
        return subprocess.CompletedProcess(command, 0, "", "")

    return runner


def test_extract_frame_at_hashes_the_real_written_bytes(tmp_path: Path) -> None:
    output = tmp_path / "frame.jpg"
    frame = extract_frame_at(
        tmp_path / "source.mp4", 12.5, output, runner=_fake_runner_writing_bytes()
    )
    assert frame.path == output
    assert frame.sha256 == __import__("hashlib").sha256(output.read_bytes()).hexdigest()


def test_extract_frame_at_raises_on_ffmpeg_failure(tmp_path: Path) -> None:
    def failing_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(command, 1, "", "boom")

    with pytest.raises(MomentGroundingError):
        extract_frame_at(tmp_path / "source.mp4", 1.0, tmp_path / "out.jpg", runner=failing_runner)


def test_ground_key_moments_drops_low_confidence_and_ungrounded() -> None:
    frames = [GroundedFrame(timestamp_seconds=10.0, path=Path("f1.jpg"), sha256="a" * 64)]
    moments = [
        KeyMoment(Timestamp(10_000), "ACTION", "real kill", confidence=0.9),  # grounded
        KeyMoment(Timestamp(10_500), "ACTION", "low confidence", confidence=0.1),  # dropped: confidence
        KeyMoment(Timestamp(90_000), "ACTION", "no nearby frame", confidence=0.9),  # dropped: no frame
    ]
    grounded = ground_key_moments(moments, frames, tolerance_seconds=5.0, min_confidence=0.5)
    assert len(grounded) == 1
    assert grounded[0][0].description == "real kill"


def test_build_candidate_marker_zeroes_rubric_on_dead_time_overlap(tmp_path: Path) -> None:
    anchor = GroundedFrame(timestamp_seconds=20.0, path=tmp_path / "anchor.jpg", sha256="b" * 64)
    moment = KeyMoment(Timestamp(20_000), "ACTION", "enemy ambush", confidence=0.9)
    dead_signal = ValueSignal(Timestamp(21_000), "DEAD_TIME", confidence=0.8)

    marker = build_candidate_marker(
        moment=moment,
        anchor_frame=anchor,
        source_path=tmp_path / "source.mp4",
        source_duration_seconds=120.0,
        frame_output_dir=tmp_path / "frames",
        value_signals=[dead_signal],
        runner=_fake_runner_writing_bytes(),
    )
    assert marker["event_rubric"]["total"] == 0
    assert marker["event_rubric"]["hard_gates"]["no_idle_over_2_seconds"] is False
    assert marker["event_rubric"]["rejection_reasons"] == ["HARD_GATE_FAILED"]


def test_build_candidate_marker_produces_real_grounded_visual_beats(tmp_path: Path) -> None:
    anchor = GroundedFrame(timestamp_seconds=20.0, path=tmp_path / "anchor.jpg", sha256="c" * 64)
    moment = KeyMoment(Timestamp(20_000), "ACTION", "sniped the attacker", confidence=0.8)

    marker = build_candidate_marker(
        moment=moment,
        anchor_frame=anchor,
        source_path=tmp_path / "source.mp4",
        source_duration_seconds=120.0,
        frame_output_dir=tmp_path / "frames",
        runner=_fake_runner_writing_bytes(),
    )

    beat_types = {beat["type"] for beat in marker["visual_beats"]}
    assert beat_types == {"hook", "escalation", "climax", "payoff"}
    for beat in marker["visual_beats"]:
        frame_path = Path(beat["frame_path"])
        assert frame_path.is_file()
        actual_sha256 = __import__("hashlib").sha256(frame_path.read_bytes()).hexdigest()
        assert beat["frame_sha256"] == actual_sha256, "every beat must hash its own real frame file"
    assert marker["threat"] is True  # ACTION signal
    assert marker["event_type"] == "intense_combat"


class _FakeAiProvider:
    def __init__(self, result: VideoAnalysisResult) -> None:
        self._result = result

    async def analyze_video(self, transcript, metadata, frames_analysis=None):
        return self._result


def test_detect_candidate_markers_end_to_end_with_fake_ai_provider(tmp_path: Path) -> None:
    sampled_frames = [
        GroundedFrame(timestamp_seconds=float(t), path=tmp_path / f"s{t}.jpg", sha256="d" * 64)
        for t in (10, 30, 50)
    ]
    analysis = VideoAnalysisResult(
        key_moments=[
            KeyMoment(Timestamp(30_000), "ACTION", "clean kill on the ridge", confidence=0.8),
            KeyMoment(Timestamp(999_000), "ACTION", "no real frame nearby", confidence=0.9),
        ],
        pacing_issues=[],
        engagement_score=0.7,
        recommendations=[],
    )
    markers = asyncio.run(
        detect_candidate_markers(
            source_path=tmp_path / "source.mp4",
            frame_output_dir=tmp_path / "frames",
            sampled_frames=sampled_frames,
            transcript="algum texto transcrito",
            source_duration_seconds=120.0,
            ai_provider=_FakeAiProvider(analysis),
            metadata={"game": "Arma Reforger"},
            runner=_fake_runner_writing_bytes(),
        )
    )
    assert len(markers) == 1
    assert markers[0]["factual_summary"] == "clean kill on the ridge"


def test_detected_marker_round_trips_through_real_pipeline_analyze(tmp_path: Path) -> None:
    """The real proof: a marker built by this module passes LiveShortsPipeline's
    independent, fail-closed frame-hash and rubric validation unmodified.
    """
    pipeline = _pipeline(tmp_path)
    source_path = _source(tmp_path)
    pipeline.capture(source_path)

    anchor = GroundedFrame(timestamp_seconds=20.0, path=tmp_path / "anchor.jpg", sha256="e" * 64)
    moment = KeyMoment(Timestamp(20_000), "ACTION", "flanked and eliminated the squad", confidence=0.9)
    marker = build_candidate_marker(
        moment=moment,
        anchor_frame=anchor,
        source_path=source_path,
        source_duration_seconds=180.0,
        frame_output_dir=pipeline.workspace / "detected_frames",
        runner=_fake_runner_writing_bytes(),
    )

    review_template = pipeline.analyze([marker], research_evidence=_research())
    candidate = review_template["candidates"][0]
    assert candidate["eligible"] is True, candidate.get("rejection_reasons")
