"""Tests for FIX10: Comprehensive thumbnail generation with research, concepts, and quality gates."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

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
    for _concept_id, evaluation in evaluations.items():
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


def test_concept_dicts_carry_real_per_concept_score():
    """Regression: each concept dict must carry its OWN real "score" key.

    Prior to the fix, concept dicts never had a "score" key at all, so
    generate_thumbnails.py's `concept.get("score", 85)` silently defaulted
    to a constant 85 for every concept regardless of title/video (the
    reported tautology). This test locks in that every concept now carries
    a real, concept-specific score.
    """
    from src.application.services.thumbnail_pipeline import ThumbnailConceptService

    service = ThumbnailConceptService()
    research = {"emerging_patterns": ["real-frame-first"]}

    concepts = service.build(
        run_id="test-run",
        video_id="test-vid",
        title="Some Title",
        research=research,
        evidence_ids=[],
    ).payload["concepts"]

    for concept in concepts:
        assert "score" in concept
        assert isinstance(concept["score"], int)
        assert 0 <= concept["score"] <= 100


def test_concept_scores_vary_with_title_not_constant():
    """Regression: per-concept scores must respond to the real title.

    Different titles must not collapse to the same constant score (the
    previously-observed 85-for-everyone tautology).
    """
    from src.application.services.thumbnail_pipeline import ThumbnailConceptService

    service = ThumbnailConceptService()
    research = {"emerging_patterns": ["real-frame-first"]}

    titles = [
        "single strong subject under threat combat close up",
        "large battlefield scale with vehicle or helicopter context flying",
        "unexpected but faithful moment from the video surprise",
    ]

    score_sets = []
    winners = []
    for title in titles:
        artifact = service.build(
            run_id="test-run",
            video_id="test-vid",
            title=title,
            research=research,
            evidence_ids=[],
        )
        scores = {c["concept_id"]: c["score"] for c in artifact.payload["concepts"]}
        score_sets.append(scores)
        winners.append(artifact.payload["winner"]["concept_id"])

    # Not all score dicts must be identical (constant-85 tautology broken).
    assert len({tuple(sorted(s.items())) for s in score_sets}) > 1
    # The per-title "winner" concept must not always collapse to the same one.
    assert len(set(winners)) > 1


def test_text_overlay_is_derived_from_real_title_not_hardcoded_none():
    """Regression: text_overlay must be derived from the real title.

    Prior to the fix, generate_thumbnails.py hardcoded text_overlay=None
    for every candidate, forcing ThumbnailTitlePairService.score() to
    always evaluate a constant, title-independent pairing score.
    """
    from src.application.services.thumbnail_pipeline import derive_text_overlay

    concept_a = {"text_strategy": "0-3 words"}
    concept_c = {"text_strategy": "minimal text"}

    overlay_1 = derive_text_overlay("Arma Reforger Intense Firefight", concept_a)
    overlay_2 = derive_text_overlay("Elden Ring Boss Rush No Damage", concept_a)

    assert overlay_1 and overlay_2
    assert overlay_1 != overlay_2  # varies with the real title
    assert "ARMA" in overlay_1

    # Different concepts (different text_strategy) derive different-length
    # overlays from the *same* title.
    overlay_short = derive_text_overlay("Arma Reforger Intense Firefight", concept_c)
    assert len(overlay_short.split()) <= len(overlay_1.split())


def test_research_payload_marks_itself_as_non_web_synthesized():
    """Regression: research artifact must be honestly marked as NOT real
    web/vidIQ research, since ThumbnailResearchService makes zero HTTP calls.
    """
    from src.application.services.thumbnail_pipeline import ThumbnailResearchService

    service = ThumbnailResearchService()
    research = service.build(
        run_id="test-run",
        video_id="test-vid",
        title="Any Title",
        game="Any Game",
        evidence_ids=[],
        queries_used=["Any Title"],
    )

    assert research.payload.get("status") == "SYNTHESIZED_LOCAL"
    assert research.payload.get("data_source") == "PATTERN_BASED_NO_WEB"


@pytest.mark.asyncio
async def test_use_case_scores_differ_across_titles_for_same_video(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """End-to-end regression proving the winner-selection tautology is fixed.

    Runs the full use case for the SAME video with different titles and
    asserts that the resulting gate scores are not identical across runs
    (the winner AND/OR the underlying score must differ per the audit's
    acceptance criteria).
    """
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    titles = [
        "Arma Reforger Intense Firefight Ambush",
        "Elden Ring Boss Rush No Damage Run",
    ]

    winners = []
    gate_score_sets = []
    for idx, title in enumerate(titles):
        result = await use_case.execute(
            video_id=f"test-video-scores-{idx}",
            video_path=str(temp_video_file),
            title=title,
            game="TestGame",
            run_id=f"test-run-scores-{idx}",
        )
        winners.append(result["winner_concept"])
        evaluations = result["artifacts"]["evaluations"]
        gate_score_sets.append(
            tuple(sorted((cid, e["gate"]["score"]) for cid, e in evaluations.items()))
        )

    # Winner differs OR the underlying gate scores differ across titles.
    assert len(set(winners)) > 1 or len(set(gate_score_sets)) > 1


@pytest.mark.asyncio
async def test_use_case_winner_is_not_constant_across_many_titles(
    temp_video_file: Path,
    mock_video_repo,
    mock_analysis_repo,
):
    """Strict regression for the "always C" (or any always-same-letter)
    constant-winner bug.

    A prior fix eliminated an "always A" tautology but an independent
    audit proved (13/13 runs) that it had merely relocated to "always C":
    each concept had a hardcoded, concept-identity-fixed overlay word
    count (A=3, B=2, C=1 words), and mobile_strength/clarity in the
    quality gate were driven almost entirely by that fixed overlay
    length, so C structurally won regardless of title content.

    This test runs the SAME video through the full use case with 5+
    meaningfully different titles (including titles engineered to match
    each concept's own visual_story/theme keywords) and asserts the
    winner set has more than one distinct value. A constant winner here
    means the selection is concept-identity-driven, not title-driven, and
    must fail this test.
    """
    use_case = GenerateThumbnailsUseCase(mock_video_repo, mock_analysis_repo)

    titles = [
        "Arma Reforger Intense Firefight Ambush",
        "single strong subject under threat combat close up",
        "large battlefield scale with vehicle or helicopter context flying",
        "unexpected but faithful moment from the video surprise",
        "PS5 Gaming Session Highlights",
        "Minecraft Survival Base Tour Day 100",
    ]

    winners = []
    for idx, title in enumerate(titles):
        result = await use_case.execute(
            video_id=f"test-video-nonconstant-{idx}",
            video_path=str(temp_video_file),
            title=title,
            game="TestGame",
            run_id=f"test-run-nonconstant-{idx}",
        )
        winners.append(result["winner_concept"])

    # The winner must NOT be identical for every title -- this is the
    # exact assertion that would have caught the "always C" regression
    # (a weak OR-based assertion on scores alone does not catch it, since
    # gate scores can differ slightly per title while the winner still
    # always collapses to the same concept).
    assert len(set(winners)) > 1, (
        f"Winner collapsed to a single concept across all titles: {winners!r}. "
        "This indicates a concept-identity-fixed structural bias, not "
        "genuine title-driven selection."
    )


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
