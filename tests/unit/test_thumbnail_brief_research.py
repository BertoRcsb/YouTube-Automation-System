"""Phase 4: real competitive thumbnail research feeding the generator.

All tests are fixture/mocked -- no network, no real YouTube or vision calls.
Vision is mocked at the VisionProvider port boundary (not anthropic internals).
"""

from unittest.mock import MagicMock, patch

import pytest

from src.application.services.thumbnail_pipeline import (
    ThumbnailBrief,
    ThumbnailResearchService,
)

VISION_PATTERNS = {
    "layout": "subject-left, action-right",
    "text_style": {"case": "upper", "max_words": 2, "placement": "top-left", "weight": "bold"},
    "color_palette": ["#FF2200", "#101010"],
    "framing": "tight close-up on operator",
    "composition_notes": ["high contrast", "single subject"],
    "dominant_visual_patterns": ["operator close-up"],
    "saturated_patterns": ["giant text"],
    "emerging_patterns": ["real-frame-first"],
}


def _fake_youtube_client(video_ids):
    """YouTube client stub returning search items with thumbnail URLs."""
    items = [
        {
            "id": {"videoId": vid},
            "snippet": {
                "title": f"title {vid}",
                "channelTitle": "chan",
                "thumbnails": {"high": {"url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}},
            },
        }
        for vid in video_ids
    ]
    client = MagicMock()
    client.service.search.return_value.list.return_value.execute.return_value = {"items": items}
    return client


class _FakeSecretProvider:
    async def get(self, key):
        return "fake-api-key"


class _FakeVisionProvider:
    """VisionProvider port fake returning a fixed JSON verdict."""

    def __init__(self, payload: dict):
        self.payload = payload
        self.calls: list[tuple[int, str]] = []

    async def analyze_images(self, images, prompt, *, max_tokens=800):
        self.calls.append((len(images), prompt))
        return self.payload


@pytest.fixture
def config_path(tmp_path):
    cfg = tmp_path / "visual_identity.yaml"
    cfg.write_text(
        """
identity:
  fonts:
    primary: "/tmp/nonexistent-font.ttf"
  brand_colors:
    text_fill: "#FFEE00"
    text_stroke: "#111111"
  logo_path: "assets/logo.png"
research:
  max_thumbnails: 4
  region: "BR"
  search_order: "viewCount"
reference_channels:
  - channel: "PsiSyn"
    game: "Arma"
  - channel: "jackfrags"
    game: "Battlefield"
"""
    )
    return cfg


@pytest.mark.asyncio
async def test_researched_brief_built_from_mocked_search_and_vision(config_path):
    service = ThumbnailResearchService(
        youtube_client=_fake_youtube_client(["vidA", "vidB", "vidC"]),
        secret_provider=_FakeSecretProvider(),
        config_path=config_path,
        vision_provider=_FakeVisionProvider(VISION_PATTERNS),
    )

    with patch.object(
        ThumbnailResearchService, "_download_thumbnail", return_value=b"\xff\xd8jpegbytes"
    ):
        research = await service.build_researched(
            run_id="run-1",
            video_id="vid-1",
            title="Arma Reforger Ambush",
            game="Arma Reforger",
            content_type="gameplay",
            evidence_ids=[],
            queries_used=["Arma Reforger gameplay"],
        )

    payload = research.payload
    assert payload["status"] == "RESEARCHED"
    assert payload["data_source"] == "YOUTUBE_API_VISION"
    brief = ThumbnailBrief.from_dict(payload["brief"])
    assert brief.data_source == "YOUTUBE_API_VISION"
    assert brief.evidence_video_ids  # real evidence video IDs recorded
    assert set(brief.evidence_video_ids) <= {"vidA", "vidB", "vidC"}
    assert brief.layout == VISION_PATTERNS["layout"]
    assert brief.color_palette == VISION_PATTERNS["color_palette"]
    # user identity merged into the brief (mirror patterns, own branding)
    assert brief.identity["brand_colors"]["text_fill"] == "#FFEE00"


@pytest.mark.asyncio
async def test_researched_queries_include_reference_channel_for_matching_game(config_path):
    yt = _fake_youtube_client(["vidA"])
    service = ThumbnailResearchService(
        youtube_client=yt,
        secret_provider=_FakeSecretProvider(),
        config_path=config_path,
        vision_provider=_FakeVisionProvider(VISION_PATTERNS),
    )

    with patch.object(ThumbnailResearchService, "_download_thumbnail", return_value=b"img"):
        research = await service.build_researched(
            run_id="r",
            video_id="v",
            title="t",
            game="Arma Reforger",
            content_type="gameplay",
            evidence_ids=[],
            queries_used=[],
        )

    queries = research.payload["queries_used"]
    assert "Arma Reforger gameplay" in queries
    assert any("PsiSyn" in q for q in queries)
    assert not any("jackfrags" in q for q in queries)  # Battlefield channel not for Arma


@pytest.mark.asyncio
async def test_failure_falls_back_to_synthesized_local(config_path):
    # No YouTube client at all -> immediate graceful fallback.
    service = ThumbnailResearchService(config_path=config_path)
    research = await service.build_researched(
        run_id="run-1",
        video_id="vid-1",
        title="Any Title",
        game="Any Game",
        content_type=None,
        evidence_ids=[],
        queries_used=["Any Title"],
    )
    assert research.payload["status"] == "SYNTHESIZED_LOCAL"
    assert research.payload["data_source"] == "PATTERN_BASED_NO_WEB"


@pytest.mark.asyncio
async def test_network_error_falls_back_to_synthesized_local(config_path):
    yt = MagicMock()
    yt.service.search.return_value.list.return_value.execute.side_effect = RuntimeError(
        "quotaExceeded"
    )
    service = ThumbnailResearchService(
        youtube_client=yt,
        secret_provider=_FakeSecretProvider(),
        config_path=config_path,
    )
    research = await service.build_researched(
        run_id="run-1",
        video_id="vid-1",
        title="Any Title",
        game="Battlefield",
        content_type="gameplay",
        evidence_ids=[],
        queries_used=[],
    )
    assert research.payload["status"] == "SYNTHESIZED_LOCAL"
    assert research.payload["data_source"] == "PATTERN_BASED_NO_WEB"


# ---------------------------------------------------------------------------
# generate_three honors the brief
# ---------------------------------------------------------------------------


def _brief_dict():
    return ThumbnailBrief(
        layout="subject-left",
        text_style={"case": "upper", "max_words": 1, "placement": "top"},
        color_palette=["#FF2200", "#101010"],
        framing="close-up",
        evidence_video_ids=["vidA"],
        data_source="YOUTUBE_API_VISION",
        identity={"brand_colors": {"text_fill": "#FFEE00", "text_stroke": "#111111"}},
    ).to_dict()


def test_brief_render_options_uses_identity_colors_and_pattern_placement():
    from src.application.services.thumbnail_generator import _brief_render_options

    options = _brief_render_options(_brief_dict())
    assert options["fill"] == "#FFEE00"
    assert options["stroke"] == "#111111"
    assert options["position"] == "top"
    assert options["max_words"] == 1


def test_brief_render_options_none_brief_is_empty():
    from src.application.services.thumbnail_generator import _brief_render_options

    assert _brief_render_options(None) == {}


def test_brief_render_options_falls_back_to_researched_palette():
    from src.application.services.thumbnail_generator import _brief_render_options

    brief = _brief_dict()
    brief["identity"] = {}
    options = _brief_render_options(brief)
    assert options["fill"] == "#FF2200"
    assert options["stroke"] == "#101010"


def _run_generate_three(tmp_path, brief):
    """Run generate_three with frame extraction stubbed by tiny PIL images."""
    from PIL import Image

    from src.application.services import thumbnail_generator

    def fake_extract(video_path, ts, out_path):
        Image.new("RGB", (1280, 720), (int(ts * 3) % 255, 80, 120)).save(out_path)
        return True

    with patch.object(thumbnail_generator, "extract_frame", side_effect=fake_extract):
        return thumbnail_generator.generate_three(
            video_path="fake.mp4",
            timestamps=[
                10.0,
                40.0,
                80.0,
                120.0,
                160.0,
                200.0,
                240.0,
                280.0,
                320.0,
                360.0,
                400.0,
                440.0,
                480.0,
                520.0,
                560.0,
            ],
            duration=600.0,
            title="Arma Reforger Intense Firefight Ambush",
            game="Arma Reforger",
            output_dir=str(tmp_path / ("with_brief" if brief else "no_brief")),
            brief=brief,
        )


def test_generate_three_honors_brief_max_words(tmp_path):
    results = _run_generate_three(tmp_path, _brief_dict())
    overlays = [c.text_overlay for c in results if c.text_overlay]
    assert overlays, "text concepts should carry an overlay"
    assert all(len(o.split()) == 1 for o in overlays)  # brief max_words = 1


def test_generate_three_unchanged_with_brief_none(tmp_path):
    results = _run_generate_three(tmp_path, None)
    assert len(results) == 3
    assert [c.concept_id for c in results] == ["A", "B", "C"]
    overlays = [c.text_overlay for c in results if c.text_overlay]
    # legacy overlay derivation (not truncated to 1 word by any brief)
    assert overlays and all(len(o.split()) >= 1 for o in overlays)


# ---------------------------------------------------------------------------
# VisionProvider port: factory selection, choose_best via port, local fallback
# ---------------------------------------------------------------------------


def test_build_vision_provider_selects_impl_per_ai_provider(monkeypatch):
    from src.infrastructure.ai.claude_vision_image_provider import (
        ClaudeVisionImageProvider,
        LocalVisionProvider,
    )
    from src.infrastructure.ai.provider_factory import build_vision_provider

    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    assert isinstance(build_vision_provider(_FakeSecretProvider()), ClaudeVisionImageProvider)
    monkeypatch.setenv("AI_PROVIDER", "claude")
    assert isinstance(build_vision_provider(_FakeSecretProvider()), ClaudeVisionImageProvider)
    monkeypatch.setenv("AI_PROVIDER", "local")
    assert isinstance(build_vision_provider(_FakeSecretProvider()), LocalVisionProvider)
    monkeypatch.delenv("AI_PROVIDER")
    assert isinstance(build_vision_provider(_FakeSecretProvider()), LocalVisionProvider)


def _make_candidates(tmp_path):
    from PIL import Image

    from src.application.services.thumbnail_generator import ThumbnailCandidate

    candidates = []
    for i, concept in enumerate(["A", "B", "C"]):
        path = tmp_path / f"thumb_{concept}.jpg"
        Image.new("RGB", (64, 36), (i * 40, 80, 120)).save(path)
        candidates.append(
            ThumbnailCandidate(
                concept_id=concept,
                image_path=str(path),
                source_timestamp=float(i),
                text_overlay=None,
                metrics={"score": 0.1 * (i + 1)},
            )
        )
    return candidates


@pytest.mark.asyncio
async def test_choose_best_uses_vision_port_verdict(tmp_path):
    from src.application.services.thumbnail_generator import choose_best

    provider = _FakeVisionProvider({"winner": "b", "reasons": ["clearer subject"]})
    winner = await choose_best(_make_candidates(tmp_path), "Some Title", vision_provider=provider)
    assert winner.concept_id == "B"
    assert winner.metrics["ai_reasons"] == ["clearer subject"]
    assert provider.calls and provider.calls[0][0] == 3


@pytest.mark.asyncio
async def test_choose_best_empty_verdict_falls_back_to_metrics(tmp_path):
    from src.application.services.thumbnail_generator import choose_best
    from src.infrastructure.ai.claude_vision_image_provider import LocalVisionProvider

    winner = await choose_best(
        _make_candidates(tmp_path), "Some Title", vision_provider=LocalVisionProvider()
    )
    assert winner.concept_id == "C"  # highest local metric score


@pytest.mark.asyncio
async def test_choose_best_no_provider_falls_back_to_metrics(tmp_path):
    from src.application.services.thumbnail_generator import choose_best

    winner = await choose_best(_make_candidates(tmp_path), "Some Title")
    assert winner.concept_id == "C"


@pytest.mark.asyncio
async def test_local_vision_provider_degrades_research_to_synthesized(config_path):
    from src.infrastructure.ai.claude_vision_image_provider import LocalVisionProvider

    service = ThumbnailResearchService(
        youtube_client=_fake_youtube_client(["vidA"]),
        secret_provider=_FakeSecretProvider(),
        config_path=config_path,
        vision_provider=LocalVisionProvider(),
    )
    with patch.object(ThumbnailResearchService, "_download_thumbnail", return_value=b"img"):
        research = await service.build_researched(
            run_id="r",
            video_id="v",
            title="t",
            game="Arma Reforger",
            content_type="gameplay",
            evidence_ids=[],
            queries_used=[],
        )
    assert research.payload["status"] == "SYNTHESIZED_LOCAL"
    assert research.payload["data_source"] == "PATTERN_BASED_NO_WEB"
