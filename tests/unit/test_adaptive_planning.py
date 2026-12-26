from src.application.workflow.adaptive_planning import AdaptiveSegmenter, build_capability_plan
from src.application.workflow.universal_contracts import ContentFormat, ContentProfile, MediaProbe


def probe(**overrides):
    values = {"duration_ms": 1_000_000, "width": 1920, "height": 1080, "fps": 30, "has_audio": True}
    values.update(overrides)
    return MediaProbe(**values)


def test_segmentation_is_deterministic_and_covers_source():
    segmenter = AdaptiveSegmenter()
    first = segmenter.build(probe(), "source", {"model": "v1"})
    second = segmenter.build(probe(), "source", {"model": "v1"})
    assert first == second
    assert first.segments[0].start_ms == 0
    assert first.segments[-1].end_ms == first.duration_ms
    assert len(first.segments) != 20


def test_speech_density_changes_window_without_niche_rules():
    segmenter = AdaptiveSegmenter()
    dense = segmenter.build(probe(speech_density=0.9), "source", {})
    sparse = segmenter.build(probe(speech_density=0.1), "source", {})
    assert len(dense.segments) > len(sparse.segments)


def test_capability_plan_fails_closed_for_missing_required_capability():
    profile = ContentProfile(
        labels=(ContentFormat.TUTORIAL,),
        confidence=0.8,
        justification="steps detected",
        speech_detected=True,
    )
    plan = build_capability_plan(profile, {"media_probe", "visual_analysis", "transcription"})
    assert "dependency_analysis" in plan.unavailable_required
    assert not plan.can_run


def test_content_without_speech_does_not_require_transcription():
    profile = ContentProfile(
        labels=(ContentFormat.GENERAL,), confidence=0.4, justification="insufficient signals"
    )
    plan = build_capability_plan(profile, {"media_probe", "visual_analysis"})
    assert "transcription" in plan.not_applicable
    assert plan.can_run
