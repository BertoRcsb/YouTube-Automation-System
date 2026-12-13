"""Tests for FIX10: Comprehensive thumbnail generation with research, concepts, and quality gates.

The 7 tests that exercised the orphaned `GenerateThumbnailsUseCase` (never
wired into the production pipeline -- the real THUMBNAILS step has always
used `thumbnail_generator.generate_three`/`choose_best`, and now the
ThumbnailStudio package) were removed when that dead code was deleted; their
substance (3 distinct concepts, quality evaluation, title-driven non-constant
winner selection) is covered against the real production path by
`tests/unit/test_thumbnail_studio.py`. The tests below exercise
`thumbnail_pipeline.py`'s classes directly, which ARE still used (by the
ThumbnailStudio's BriefBuilder/CORE fallback) and remain fully valid.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image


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
