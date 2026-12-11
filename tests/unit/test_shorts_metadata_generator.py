"""Generated Shorts metadata must clear the pipeline gates it was built for."""

from __future__ import annotations

from typing import Any

import pytest

from src.application.services.shorts_metadata_generator import (
    CTA_MAX_CHARS,
    TITLE_MAX_CHARS,
    ShortsMetadataError,
    build_description,
    build_shorts_metadata,
    build_title,
    fit_tags,
    tag_list_cost,
)

_SUMMARY = (
    "Sniper posicionado numa laje engaja uma base inimiga do outro lado do vale."
)
_CTA = "Comente se você seguraria essa base."


def _candidate() -> dict[str, Any]:
    return {
        "candidate_id": "short-test",
        "factual_summary": _SUMMARY,
        "marker_evidence_id": "marker:short-test",
        "visual_beats": [
            {"type": "hook", "evidence_id": "frame:hook"},
            {"type": "climax", "evidence_id": "frame:climax"},
            {"type": "payoff", "evidence_id": "frame:payoff"},
        ],
    }


def _research() -> dict[str, Any]:
    return {
        "verified_keywords": [
            {"term": "sniper", "evidence_ids": ["research:cmp-a", "research:cmp-b"]},
            {"term": "ps5", "evidence_ids": ["research:dist"]},
        ]
    }


def test_quoted_tags_cost_two_extra_characters() -> None:
    assert tag_list_cost(["sniper"]) == 6
    assert tag_list_cost(["arma reforger"]) == 15
    assert tag_list_cost(["sniper", "arma reforger"]) == 22


def test_fit_tags_respects_the_real_budget_and_drops_duplicates() -> None:
    pool = ["arma reforger", "ARMA REFORGER", "sniper", "ps5"]

    # The full set costs 26, so a budget of 25 must leave the last tag out.
    tight = fit_tags(pool, budget=25)
    assert tight == ["arma reforger", "sniper"]
    assert tag_list_cost(tight) <= 25

    # One more character of budget lets it fit exactly.
    exact = fit_tags(pool, budget=26)
    assert exact == ["arma reforger", "sniper", "ps5"]
    assert tag_list_cost(exact) == 26


def test_description_opens_with_the_summary_and_contains_the_cta() -> None:
    description = build_description(factual_summary=_SUMMARY, cta=_CTA)

    assert description.startswith(_SUMMARY)
    assert _CTA in description


def test_description_rejects_an_overlong_cta() -> None:
    with pytest.raises(ShortsMetadataError, match="at most"):
        build_description(factual_summary=_SUMMARY, cta="x" * (CTA_MAX_CHARS + 1))


def test_title_puts_the_game_first_and_never_duplicates_it() -> None:
    title = build_title(event_headline="sniper na laje", game="Arma Reforger")
    assert title == "ARMA REFORGER PS5: SNIPER NA LAJE #shorts"

    redundant = build_title(event_headline="Arma Reforger: sniper na laje", game="Arma Reforger")
    assert redundant == "ARMA REFORGER PS5: SNIPER NA LAJE #shorts"


def test_title_is_truncated_to_the_youtube_limit() -> None:
    title = build_title(event_headline="E" * 200, game="Arma Reforger")

    assert len(title) <= TITLE_MAX_CHARS
    assert title.startswith("ARMA REFORGER PS5: ")
    assert title.endswith("#shorts")


def test_generated_metadata_carries_every_required_evidence_field() -> None:
    metadata = build_shorts_metadata(
        _candidate(),
        _research(),
        event_headline="SNIPER NA LAJE SEGURANDO A BASE",
        cta=_CTA,
        related_video_id="DHJAQHlKtJc",
        tag_candidates=["arma reforger", "sniper", "ps5"],
        primary_keyword="sniper",
    )

    assert metadata["metadata_factual"] is True
    assert metadata["factual_evidence_ids"] == ["marker:short-test"]
    assert metadata["packaging_promise_evidence_ids"] == ["frame:climax", "frame:payoff"]
    assert metadata["layout_mode"] == "honest_graphic"
    assert metadata["seo"]["primary_keyword"] == "sniper"
    assert metadata["seo"]["evidence_ids"] == ["research:cmp-a", "research:cmp-b"]
    assert metadata["music"] == {"mode": "none", "track_id": None}
    assert _SUMMARY in metadata["description"]
    assert metadata["cta"] in metadata["description"]
    assert metadata["tag_list_cost"] <= 500


def test_promise_requires_climax_or_payoff_frames() -> None:
    candidate = _candidate()
    candidate["visual_beats"] = [{"type": "hook", "evidence_id": "frame:hook"}]

    with pytest.raises(ShortsMetadataError, match="climax or payoff"):
        build_shorts_metadata(
            candidate,
            _research(),
            event_headline="SNIPER NA LAJE",
            cta=_CTA,
            related_video_id="DHJAQHlKtJc",
            tag_candidates=["sniper"],
        )


def test_unknown_keyword_is_rejected_instead_of_invented() -> None:
    with pytest.raises(ShortsMetadataError, match="no research evidence"):
        build_shorts_metadata(
            _candidate(),
            _research(),
            event_headline="SNIPER NA LAJE",
            cta=_CTA,
            related_video_id="DHJAQHlKtJc",
            tag_candidates=["sniper"],
            primary_keyword="termo inventado",
        )


def test_title_and_description_pull_per_game_packaging_from_series_templates() -> None:
    """Per-media profiles drive packaging; missing profile stays generic."""
    gt7_title = build_title(event_headline="ultrapassagem na curva final", game="Gran Turismo 7")
    assert gt7_title.startswith("GRAN TURISMO 7: ")
    assert "ARMA REFORGER" not in gt7_title

    arma_title = build_title(event_headline="sniper na laje", game="Arma Reforger")
    assert arma_title != build_title(event_headline="sniper na laje")
    assert "ARMA REFORGER" not in build_title(event_headline="sniper na laje")

    gt7_description = build_description(
        factual_summary=_SUMMARY, cta=_CTA, game="Gran Turismo 7"
    )
    assert "#granturismo7" in gt7_description
    assert "#armareforger" not in gt7_description


def test_generation_is_deterministic() -> None:
    kwargs: dict[str, Any] = {
        "event_headline": "SNIPER NA LAJE",
        "cta": _CTA,
        "related_video_id": "DHJAQHlKtJc",
        "tag_candidates": ["arma reforger", "sniper"],
        "primary_keyword": "sniper",
    }
    first = build_shorts_metadata(_candidate(), _research(), **kwargs)
    second = build_shorts_metadata(_candidate(), _research(), **kwargs)

    assert first == second
