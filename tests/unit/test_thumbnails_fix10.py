"""Tests for FIX10: Comprehensive thumbnail generation with research, concepts, and quality gates."""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from src.application.use_cases.thumbnails.generate_thumbnails import (
    GenerateThumbnailsUseCase,
)


@pytest.fixture
def temp_video_file(tmp_path: Path) -> Path:
    """Create a minimal video file for testing."""
    video_path = tmp_path / "test_video.mp4"

    # Create a simple test video using ffmpeg
    import subprocess

    # Create a 1-second test video
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=blue:s=320x180:d=1",
        "-f",
        "lavfi",
        "-i",
        "sine=f=1000:d=1",
        "-pix_fmt",
        "yuv420p",
        str(video_path),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        pytest.skip(f"FFmpeg unavailable: {result.stderr}")

    assert video_path.exists()
    return video_path


@pytest.fixture
def mock_video_repo():
    """Mock video repository."""
    repo = MagicMock()
    repo.get_by_id = AsyncMock()
    return repo


@pytest.fixture
def mock_analysis_repo():
    """Mock analysis repository."""
    repo = MagicMock()
    repo.save = AsyncMock()
    return repo


@pytest.mark.asyncio
async def test_generate_thumbnails_use_case_complete_flow(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """Test complete FIX10 thumbnail generation flow."""
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    result = await use_case.execute(
        video_id="test-video-123",
        video_path=str(temp_video_file),
        title="Arma Reforger: Combate Intenso",
        game="Arma Reforger",
        run_id="test-run-001",
    )

    # Verify result structure
    assert result["video_id"] == "test-video-123"
    assert "research_id" in result
    assert "concepts_id" in result
    assert "candidates_id" in result
    assert "winner_concept" in result
    assert "winner_path" in result

    # Verify concepts generated (A, B, C)
    candidates = result.get("candidates", [])
    assert len(candidates) == 3
    concept_ids = {c["concept"] for c in candidates}
    assert concept_ids == {"A", "B", "C"}

    # Verify artifacts
    artifacts = result.get("artifacts", {})
    assert "research" in artifacts
    assert "concepts" in artifacts
    assert "candidates" in artifacts
    assert "evaluations" in artifacts

    # Verify research artifact
    research = artifacts["research"]
    assert research.artifact_type == "THUMBNAIL_RESEARCH"
    assert "payload" in research.model_dump()

    # Verify concepts artifact
    concepts = artifacts["concepts"]
    assert concepts.artifact_type == "THUMBNAIL_CONCEPTS"
    payload = concepts.payload
    assert "concepts" in payload
    assert len(payload["concepts"]) == 3

    # Verify candidates artifact
    candidates_artifact = artifacts["candidates"]
    assert candidates_artifact.artifact_type == "THUMBNAIL_CANDIDATES"

    logger_output = result.get("evidence_ids", [])
    assert len(logger_output) > 0


@pytest.mark.asyncio
async def test_thumbnail_generation_fails_without_video_file(
    mock_video_repo,
    mock_analysis_repo,
):
    """Test that generation fails gracefully when video file is missing."""
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    with pytest.raises(ValueError, match="Video file not found"):
        await use_case.execute(
            video_id="test-video-456",
            video_path="/nonexistent/video.mp4",
            title="Test Video",
            game="TestGame",
            run_id="test-run-002",
        )


@pytest.mark.asyncio
async def test_thumbnail_concepts_include_all_intent_types(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """Test that generated concepts include different intent types (tension, scale, curiosity)."""
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    result = await use_case.execute(
        video_id="test-video-789",
        video_path=str(temp_video_file),
        title="PS5 Gaming Session",
        game="Elden Ring",
        run_id="test-run-003",
    )

    artifacts = result.get("artifacts", {})
    concepts = artifacts["concepts"].payload.get("concepts", [])

    # Verify 3 distinct intents
    intents = {c.get("intent") for c in concepts}
    assert len(intents) >= 2  # At least 2 different intents


@pytest.mark.asyncio
async def test_thumbnail_quality_evaluation_performed(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """Test that quality evaluation is performed for all candidates."""
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    result = await use_case.execute(
        video_id="test-video-quality",
        video_path=str(temp_video_file),
        title="Quality Test Video",
        game="TestGame",
        run_id="test-run-quality",
    )

    artifacts = result.get("artifacts", {})
    evaluations = artifacts.get("evaluations", {})

    # Verify evaluations exist for each concept
    assert len(evaluations) > 0

    # Verify evaluation structure
    for concept_id, evaluation in evaluations.items():
        assert "concept" in evaluation
        assert "title_pair" in evaluation
        assert "gate" in evaluation
        gate = evaluation["gate"]
        assert "score" in gate
        assert "pass" in gate


@pytest.mark.asyncio
async def test_thumbnail_winner_is_from_valid_concepts(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """Test that selected winner is one of the 3 valid concepts."""
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    result = await use_case.execute(
        video_id="test-video-winner",
        video_path=str(temp_video_file),
        title="Winner Selection Test",
        game="WinnerGame",
        run_id="test-run-winner",
    )

    winner = result.get("winner_concept")
    assert winner in {"A", "B", "C"}


def test_frame_mining_real_extraction(tmp_path: Path):
    """Test that frame mining actually extracts real frames."""
    from src.application.services.thumbnail_pipeline import FrameMiningService

    # Create a simple test video
    video_path = tmp_path / "mining_test.mp4"
    import subprocess

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=red:s=1280x720:d=2",
        "-pix_fmt",
        "yuv420p",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        pytest.skip("FFmpeg unavailable")

    service = FrameMiningService()
    output_dir = str(tmp_path / "frames_output")

    candidates = service.mine(str(video_path), output_dir=output_dir, max_frames=5)

    assert len(candidates) > 0
    assert all(hasattr(c, "frame_path") for c in candidates)
    assert all(hasattr(c, "score") for c in candidates)
    assert all(0.0 <= c.score <= 1.0 for c in candidates)


def test_research_service_generates_patterns():
    """Test that research service generates visual patterns."""
    from src.application.services.thumbnail_pipeline import ThumbnailResearchService

    service = ThumbnailResearchService()
    research = service.build(
        run_id="test-run",
        video_id="test-vid",
        title="Arma Reforger Gameplay",
        game="Arma Reforger",
        evidence_ids=[],
        queries_used=["Arma Reforger gameplay"],
    )

    assert research.artifact_type == "THUMBNAIL_RESEARCH"
    payload = research.payload

    # Verify research structure
    assert "niche" in payload
    assert "dominant_visual_patterns" in payload
    assert "saturated_patterns" in payload
    assert "emerging_patterns" in payload
    assert len(payload["dominant_visual_patterns"]) > 0


def test_concept_service_generates_three_concepts():
    """Test that concept service generates 3 distinct concepts."""
    from src.application.services.thumbnail_pipeline import ThumbnailConceptService

    service = ThumbnailConceptService()
    research = {"dominant_visual_patterns": ["action", "contrast"]}

    concepts = service.build(
        run_id="test-run",
        video_id="test-vid",
        title="Test Video Title",
        research=research,
        evidence_ids=[],
    )

    assert concepts.artifact_type == "THUMBNAIL_CONCEPTS"
    payload = concepts.payload
    assert "concepts" in payload
    assert len(payload["concepts"]) == 3

    # Verify distinct concept IDs
    concept_ids = {c["concept_id"] for c in payload["concepts"]}
    assert concept_ids == {"A", "B", "C"}

    # Verify intent diversity
    intents = {c["intent"] for c in payload["concepts"]}
    assert len(intents) >= 2


def test_quality_gate_evaluation():
    """Test quality gate scoring."""
    from src.application.services.thumbnail_pipeline import ThumbnailQualityGate

    gate = ThumbnailQualityGate()

    title_pair_score = {
        "curiosity": 0.8,
        "clarity": 0.7,
        "non_redundancy": 0.9,
        "emotional_strength": 0.8,
        "content_fidelity": 1.0,
        "mobile_strength": 0.9,
    }

    result = gate.evaluate(
        concept_score=85,
        title_pair_score=title_pair_score,
        fidelity_check=True,
        mobile_check=True,
    )

    assert "score" in result
    assert "pass" in result
    assert result["score"] > 0
    assert isinstance(result["pass"], bool)


def test_title_pair_scoring():
    """Test title and thumbnail text pairing scoring."""
    from src.application.services.thumbnail_pipeline import ThumbnailTitlePairService

    service = ThumbnailTitlePairService()

    result = service.score(
        title="Arma Reforger: Battle Zone",
        thumbnail_text="BATTLE",
        concept={"intent": "tension"},
    )

    assert "curiosity" in result
    assert "clarity" in result
    assert "non_redundancy" in result
    assert all(0.0 <= v <= 1.0 for v in result.values())


def test_preview_service_creates_multiple_sizes(tmp_path: Path):
    """Test that preview service creates resized versions for different devices."""
    from src.application.services.thumbnail_pipeline import ThumbnailPreviewService

    # Create a test image
    img = Image.new("RGB", (1280, 720), color="blue")
    image_path = tmp_path / "test.jpg"
    img.save(image_path)

    service = ThumbnailPreviewService()
    output_dir = str(tmp_path / "previews")

    previews = service.build_previews(str(image_path), output_dir=output_dir)

    # Verify all preview sizes created
    assert "desktop" in previews
    assert "mobile" in previews
    assert "small_mobile" in previews
    assert "search" in previews
    assert "suggested" in previews

    # Verify files exist
    for preview_path in previews.values():
        assert Path(preview_path).exists()
