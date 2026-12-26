"""Synthetic narrative gate fixtures F01-F04; not empirical review."""

from copy import deepcopy

import pytest

from src.application.services.shorts_narrative_gate import evaluate_narrative_gate

SOURCE_HASH = "a" * 64
IDENTITY = {"source_id": "vod-a", "sha256": SOURCE_HASH, "episode_id": "episode-a"}


def segment(start, end):
    return {**IDENTITY, "start": start, "end": end}


def beat(kind, start, end, modality="audio"):
    return {
        **segment(start, end),
        "kind": kind,
        "modality": modality,
        "description": f"Synthetic observed {kind}",
        "evidence_ref": f"fixture:{kind}",
        "evidence_sha256": "b" * 64,
        "reviewer_id": "synthetic-reviewer",
    }


def candidate(modality="audio"):
    return {
        "mode": "episode",
        "sources": [{"source_id": "vod-a", "sha256": SOURCE_HASH}],
        "segments": [segment(10, 26)],
        "beats": [
            beat("setup", 10, 13, modality),
            beat("event", 13, 19, modality),
            beat("reaction", 19, 26, modality),
        ],
        "reviewer": {
            "reviewer_id": "synthetic-reviewer",
            "attested": True,
            "coherent": True,
            "non_truncated": True,
            "truthful": True,
            "meaningful_event": True,
            "no_menu_or_empty": True,
            "reviewed_full_source_intervals": True,
            "continuity_preserved": True,
        },
        "signals": {"activity": 999, "sound": 999},
    }


def test_f01_explosion_noise_without_observed_payoff_rejected():
    value = candidate("visual")
    value["beats"].pop()
    assert not evaluate_narrative_gate(value)["passed"]


def test_f02_audio_only_punchline_without_visual_peak():
    value = candidate()
    value["signals"] = {}
    assert evaluate_narrative_gate(value)["decision"] == "EDIT_PLAN_VERIFIED"


@pytest.mark.parametrize(
    "flag",
    [
        "non_truncated",
        "truthful",
        "meaningful_event",
        "no_menu_or_empty",
        "coherent",
        "continuity_preserved",
    ],
)
def test_f02_f03_explicit_negative_attestation_rejected(flag):
    value = candidate()
    value["reviewer"][flag] = False
    assert evaluate_narrative_gate(value)["decision"] == "REJECTED"


def test_f03_visual_only_story():
    value = candidate("visual")
    assert evaluate_narrative_gate(value)["passed"]


def test_f03_empty_menu_no_evidence():
    value = candidate("visual")
    value["beats"] = []
    value["reviewer"]["no_menu_or_empty"] = False
    assert evaluate_narrative_gate(value)["decision"] == "REJECTED"


def montage():
    value = candidate("visual")
    value["segments"] = [segment(0, 20), segment(35, 50), segment(80, 97)]
    value["beats"] = [
        beat("setup", 0, 20, "visual"),
        beat("event", 35, 50, "visual"),
        beat("consequence", 80, 97, "visual"),
    ]
    return value


def test_f04_same_episode_three_intervals_52s():
    result = evaluate_narrative_gate(montage())
    assert result["passed"] and result["duration_seconds"] == 52
    assert not result["preferred_duration"]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda v: v["segments"][2].update(end=106),
        lambda v: v["segments"][1].update(start=19),
        lambda v: v["segments"].reverse(),
        lambda v: v["segments"][1].update(episode_id="episode-b"),
        lambda v: v["segments"][2].update(end=90),
        lambda v: v["segments"][1].update(sha256="b" * 64),
        lambda v: v["beats"][1].update(sha256="c" * 64),
        lambda v: v["beats"][1].update(evidence_ref=""),
        lambda v: v["beats"][1].update(evidence_sha256="not-a-hash"),
        lambda v: v["beats"][1].update(reviewer_id="other"),
        lambda v: v["beats"][1].update(start=20, end=35),
        lambda v: v["beats"].reverse(),
        lambda v: v["segments"][0].update(start=float("nan")),
        lambda v: v["segments"][0].update(start=False),
        lambda v: v["sources"].append(deepcopy(v["sources"][0])),
        lambda v: v.update(mode="thematic_montage"),
    ],
)
def test_f04_invalid_timeline_or_identity_blocked(mutation):
    value = montage()
    mutation(value)
    assert not evaluate_narrative_gate(value)["passed"]


def test_reject_payoff_ending_before_setup_and_event():
    value = candidate()
    value["beats"] = [
        beat("setup", 10, 26),
        beat("event", 11, 26),
        beat("reaction", 12, 13),
    ]
    assert not evaluate_narrative_gate(value)["passed"]


def test_brief_ordered_overlaps_with_distinct_ends_remain_eligible():
    value = candidate()
    value["beats"] = [
        beat("setup", 10, 15),
        beat("event", 14, 20),
        beat("reaction", 19, 26),
    ]
    assert evaluate_narrative_gate(value)["passed"]


def test_under_preferred_duration_not_blocked_when_coherent():
    value = candidate()
    value["segments"] = [segment(0, 5)]
    value["beats"] = [beat("setup", 0, 1), beat("event", 1, 3), beat("reaction", 3, 5)]
    assert evaluate_narrative_gate(value)["passed"]
    assert not evaluate_narrative_gate(value)["preferred_duration"]


def test_incomplete_review_is_not_rejection_or_pass():
    value = candidate()
    del value["reviewer"]["reviewed_full_source_intervals"]
    result = evaluate_narrative_gate(value)
    assert result["decision"] == "REVIEW_REQUIRED"


@pytest.mark.parametrize("value", [None, {}, [], {"sources": 3}, {"segments": ["invalid"]}])
def test_malformed_contract_fails_closed(value):
    result = evaluate_narrative_gate(value)
    assert not result["passed"]


@pytest.mark.parametrize("invalid", [None, False, "10", float("inf"), float("nan")])
def test_invalid_interval_endpoint_types_fail_closed(invalid):
    value = candidate()
    value["segments"][0]["end"] = invalid
    assert evaluate_narrative_gate(value)["decision"] == "REJECTED"
