from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image

from src.application.services.shorts_visual_evidence import ShortsVisualEvidence, sha256_file


def _image_runner(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    output = Path(command[-1])
    output.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1920, 1080), (32, 64, 96)).save(output)
    return subprocess.CompletedProcess(command, 0, "", "")


def test_visual_evidence_generates_hashed_beats_and_storyboard(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    service = ShortsVisualEvidence(runner=_image_runner)
    markers = {
        "markers": [
            {
                "start": 10,
                "end": 30,
                "visual_beats": [
                    {
                        "type": beat,
                        "timestamp": timestamp,
                        "observed_description": f"{beat} visível",
                    }
                    for beat, timestamp in zip(
                        ("hook", "escalation", "climax", "payoff"),
                        (10.5, 14.0, 22.0, 29.0),
                        strict=False,
                    )
                ],
            }
        ]
    }

    result = service.evidence_markers(
        source=source,
        markers_document=markers,
        workspace=tmp_path / "workspace",
    )

    assert result["schema_version"] == 2
    assert Path(result["storyboard_path"]).is_file()
    assert sha256_file(Path(result["storyboard_path"])) == result["storyboard_sha256"]
    for beat in result["markers"][0]["visual_beats"]:
        assert sha256_file(Path(beat["frame_path"])) == beat["frame_sha256"]


def test_render_comparison_generates_hook_climax_payoff_hashes(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    render = tmp_path / "render.mp4"
    source.write_bytes(b"source")
    render.write_bytes(b"render")
    candidate = {
        "start": 10,
        "end": 30,
        "visual_beats": [
            {"type": "hook", "timestamp": 10.5},
            {"type": "escalation", "timestamp": 14.0},
            {"type": "climax", "timestamp": 22.0},
            {"type": "payoff", "timestamp": 29.0},
        ],
    }

    comparisons = ShortsVisualEvidence(runner=_image_runner).compare_candidate(
        source=source,
        render=render,
        candidate=candidate,
        output_dir=tmp_path / "comparisons",
    )

    assert {item["type"] for item in comparisons} == {"hook", "climax", "payoff"}
    for item in comparisons:
        for prefix in ("source", "render", "comparison"):
            path = Path(item[f"{prefix}_frame_path"])
            assert sha256_file(path) == item[f"{prefix}_frame_sha256"]
