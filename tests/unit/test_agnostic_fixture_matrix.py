import pytest

from src.application.workflow.adaptive_planning import build_capability_plan
from src.application.workflow.universal_contracts import ContentFormat, ContentProfile


@pytest.mark.parametrize(
    ("label", "speech", "available", "can_run"),
    [
        (ContentFormat.GAMEPLAY, True, {"media_probe", "visual_analysis", "transcription"}, True),
        (ContentFormat.PODCAST, True, {"media_probe", "visual_analysis", "transcription"}, False),
        (
            ContentFormat.TUTORIAL,
            True,
            {"media_probe", "visual_analysis", "transcription", "dependency_analysis"},
            True,
        ),
        (
            ContentFormat.INTERVIEW,
            True,
            {"media_probe", "visual_analysis", "transcription", "speaker_turns"},
            True,
        ),
        (ContentFormat.MUSIC, False, {"media_probe", "visual_analysis"}, False),
        (ContentFormat.SHORT, True, {"media_probe", "visual_analysis", "transcription"}, True),
        (ContentFormat.GENERAL, False, {"media_probe", "visual_analysis"}, True),
    ],
)
def test_capability_matrix_is_profile_driven(label, speech, available, can_run):
    profile = ContentProfile(
        labels=(label,), confidence=0.7, justification="fixture", speech_detected=speech
    )
    plan = build_capability_plan(profile, available)
    assert plan.can_run is can_run


def test_unknown_content_stays_general_and_supports_override():
    profile = ContentProfile(
        labels=(ContentFormat.GENERAL,),
        confidence=0.1,
        justification="no reliable format signal",
        override=ContentFormat.REVIEW,
    )
    assert profile.labels == (ContentFormat.GENERAL,)
    assert profile.override == ContentFormat.REVIEW
