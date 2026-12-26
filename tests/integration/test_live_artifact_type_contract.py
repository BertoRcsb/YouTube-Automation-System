"""Local live artifact contract tests using real files and workflow objects."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from src.application.graphs.nodes.live_nodes import (
    _load_json_from_path,
    _pipeline_for,
    node_recording_brief,
)
from src.application.graphs.state import RunState
from src.application.services.live_shorts_pipeline import LiveShortsPipeline, PipelineGateError


@pytest.mark.integration
def test_required_and_optional_artifact_contract(tmp_path: Path) -> None:
    artifact = tmp_path / "artifact.json"
    assert LiveShortsPipeline._read_json(artifact, required=False) is None
    with pytest.raises(PipelineGateError, match="Required pipeline artifact"):
        LiveShortsPipeline._read_json(artifact, required=True)
    artifact.write_text(json.dumps({"ready": True}), encoding="utf-8")
    assert LiveShortsPipeline._read_json(artifact, required=True) == {"ready": True}
    assert _load_json_from_path(artifact) == {"ready": True}
    artifact.write_text("[]", encoding="utf-8")
    with pytest.raises(PipelineGateError, match="must contain an object"):
        LiveShortsPipeline._read_json(artifact, required=True)
    with pytest.raises(ValueError, match="Expected a JSON object"):
        _load_json_from_path(artifact)


@pytest.mark.integration
def test_invalid_live_identity_fails_closed(tmp_path: Path) -> None:
    state: RunState = {"workspace": str(tmp_path / "live" / "shorts_pipeline")}
    with pytest.raises(PipelineGateError, match="valid live_id"):
        _pipeline_for(None, state)
    assert not (tmp_path / "live").exists()


@pytest.mark.integration
def test_real_recording_brief_uses_workspace_and_game(tmp_path: Path) -> None:
    workspace = tmp_path / "live-001" / "shorts_pipeline"
    state: RunState = {"live_id": "live-001", "workspace": str(workspace), "game": "Arma Reforger"}
    media = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=1280x720:r=12:d=1",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-pix_fmt",
            "yuv420p",
            str(media),
        ],
        check=True,
        timeout=60,
    )
    pipeline = _pipeline_for("live-001", state)
    pipeline.capture(media)
    # A persisted local decision document with zero eligible candidates.
    pipeline._write_json(workspace / "candidates.json", {"candidates": []})
    asyncio.run(node_recording_brief(state))
    brief = json.loads((workspace / "recording_brief.json").read_text(encoding="utf-8"))
    assert brief["live_id"] == "live-001"
    assert brief["objective"] == "Demonstrar uma ação de Arma Reforger com resultado legível"
    assert brief["remote_writes_performed"] is False
