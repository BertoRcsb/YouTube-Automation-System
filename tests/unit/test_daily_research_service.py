from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from src.application.services import daily_research as service


@pytest.fixture(autouse=True)
def synchronous_thread_calls(monkeypatch):
    async def run(function, *args, **kwargs):
        return function(*args, **kwargs)

    monkeypatch.setattr(service.asyncio, "to_thread", run)


class FakeYouTube:
    credentials = object()

    def __init__(self, owner_id: str = "owner"):
        self.owner_id = owner_id
        self.history_calls = 0
        self.enrichment_batches: list[list[str]] = []
        self.country_batches: list[list[str]] = []
        self.countries: dict[str, str | None] = {}
        self.service = self

    def channels(self):
        return self

    def list(self, *, part, **kwargs):
        assert part == "snippet"
        ids = kwargs["id"].split(",")
        self.country_batches.append(ids)

        def execute():
            return {
                "items": [
                    {"id": channel, "snippet": {"country": country} if country else {}}
                    for channel in ids
                    if (
                        country := self.countries.get(
                            channel, "BR" if channel.startswith("br-") else "US"
                        )
                    )
                    != "MISSING"
                ]
            }

        return SimpleNamespace(execute=execute)

    async def get_authenticated_channel(self):
        return SimpleNamespace(youtube_channel_id=self.owner_id, uploads_playlist_id="uploads")

    async def list_channel_videos(self, _uploads):
        self.history_calls += 1
        return [], 1

    async def enrich_video_metadata(self, video_ids):
        self.enrichment_batches.append(list(video_ids))
        return {
            video_id: SimpleNamespace(
                title="",
                published_at=None,
                duration_seconds=(45 if video_id == "int-1" else 3600),
                view_count=100,
                like_count=10,
                comment_count=2,
            )
            for video_id in video_ids
        }


def _search_row(i: int, *, market: str, title: str | None = None) -> dict:
    published = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    return {
        "video_id": f"{market}-{i}",
        "channel_id": f"{market}-channel-{i}",
        "channel": f"Channel {i}",
        "title": title or "Arma Reforger Gameplay Highlights",
        "published_at": published,
        "live_broadcast_content": None,
    }


@pytest.fixture
def fake_analytics(monkeypatch):
    from src.infrastructure.youtube import youtube_analytics_client

    class Analytics:
        def __init__(self, _credentials):
            pass

        async def get_video_metrics(self, _ids, _start, _end):
            return [{"video_id": "owner-video", "views": 123}]

    monkeypatch.setattr(youtube_analytics_client, "YouTubeAnalyticsClient", Analytics)


@pytest.mark.asyncio
async def test_collect_fills_markets_with_bounded_alternate_search_and_one_reference_batch(
    monkeypatch, fake_analytics
):
    yt = FakeYouTube()
    calls: list[tuple[str, str]] = []
    durations: list[str | None] = []

    async def history(_playlist):
        return [SimpleNamespace(youtube_video_id="owner-video", title="Arma Reforger")], 1

    monkeypatch.setattr(yt, "list_channel_videos", history)

    async def search(self, query, *, region, video_duration, **_kwargs):
        calls.append((region, query))
        durations.append(video_duration)
        if region == "BR" and len([call for call in calls if call[0] == "BR"]) == 1:
            return [_search_row(i, market="br") for i in range(5)]
        if region == "BR":
            return [
                _search_row(i, market="br", title="Arma Reforger Highlights") for i in range(5, 10)
            ]
        return [
            _search_row(
                i,
                market="int",
                title=(
                    "Arma Reforger Live Operation"
                    if i == 0
                    else "Arma Reforger #Shorts"
                    if i == 1
                    else "Arma Reforger Edited Highlights"
                ),
            )
            for i in range(10)
        ]

    monkeypatch.setattr(
        "src.infrastructure.trends.youtube_search_provider.SearchProvider.search_strict", search
    )
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Arma Reforger", platform="PS5"
    )

    assert result["complete"] is True
    assert len(result["brazilian_references"]) == 10
    assert len(result["international_references"]) == 10
    ids = [
        ref["channel_id"]
        for ref in result["brazilian_references"] + result["international_references"]
    ]
    assert len(ids) == len(set(ids)) == 20
    assert len([call for call in calls if call[0] == "BR"]) == 2
    assert set(durations) == {"any"}
    assert [len(batch) for batch in yt.enrichment_batches] == [1, 20]
    comparison = result["format_comparisons"]
    assert comparison["live"]["sample_count"] == 1
    assert comparison["short"]["sample_count"] == 1
    assert comparison["edited_video"]["sample_count"] >= 1
    assert result["youtube_analytics"]["status"] == "AVAILABLE"
    assert result["brazilian_references"][0]["search_cohort"] == "BR"
    assert result["brazilian_references"][0]["channel_country"] == "BR"
    assert result["provenance"][-1]["search_region_is_not_channel_country"] is True


@pytest.mark.asyncio
async def test_owner_mismatch_skips_owner_history_and_analytics_but_keeps_checkpoint(monkeypatch):
    yt = FakeYouTube(owner_id="someone-else")

    async def search(self, *_args, **_kwargs):
        return []

    monkeypatch.setattr(
        "src.infrastructure.trends.youtube_search_provider.SearchProvider.search_strict", search
    )
    previous = {
        "vidiq": {
            "status": "AVAILABLE",
            "used": True,
            "cost_receipts": [{"tool": "keyword", "charged": 2}],
        },
        "vidiq_research": {
            "keyword_research": {"status": "AVAILABLE", "result": {"keywords": ["Arma"]}}
        },
    }
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Arma Reforger", platform="PS5", previous=previous
    )

    assert yt.history_calls == 0
    assert yt.enrichment_batches == []
    assert result["youtube_analytics"]["reason"] == "RuntimeError"
    assert result["vidiq"] == previous["vidiq"]
    assert result["vidiq_research"] == previous["vidiq_research"]
    assert result["checkpointable"] is True


@pytest.mark.asyncio
async def test_country_evidence_controls_market_and_unknowns_are_excluded(monkeypatch):
    yt = FakeYouTube()
    yt.countries = {
        "br-channel-0": "US",
        "br-channel-1": None,
        "br-channel-2": "MISSING",
        "br-channel-3": "invalid",
        "int-channel-0": "BR",
    }

    async def search(self, _query, *, region, **_kwargs):
        return [_search_row(i, market="br" if region == "BR" else "int") for i in range(12)]

    monkeypatch.setattr(
        "src.infrastructure.trends.youtube_search_provider.SearchProvider.search_strict", search
    )
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Arma Reforger", platform="PS5"
    )
    br = result["brazilian_references"]
    international = result["international_references"]
    assert all(r["channel_country"] == "BR" for r in br)
    assert all(r["channel_country"] == "US" for r in international)
    assert any(
        r["channel_id"] == "int-channel-0" and r["search_cohort"] == "INTERNATIONAL" for r in br
    )
    assert any(
        r["channel_id"] == "br-channel-0" and r["search_cohort"] == "BR" for r in international
    )
    evidence = result["provenance"][-1]
    assert evidence["unknown_count"] == 3
    assert result["complete"] is False


@pytest.mark.asyncio
async def test_checkpoint_country_revalidated_and_lookup_failure_excludes(monkeypatch):
    yt = FakeYouTube()
    row = _search_row(1, market="br")
    row.update(channel_country="BR", channel_country_status="DECLARED")
    previous = {
        "channel_id": "owner",
        "game": "Game",
        "platform": "PS5",
        "brazilian_references": [row],
    }

    async def search(self, *_args, **_kwargs):
        return []

    monkeypatch.setattr(
        "src.infrastructure.trends.youtube_search_provider.SearchProvider.search_strict", search
    )
    yt.countries[row["channel_id"]] = "US"
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Game", platform="PS5", previous=previous
    )
    assert result["counts"]["brazilian_references"] == 0
    assert result["international_references"][0]["channel_country"] == "US"
    yt.service = None
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Game", platform="PS5", previous=previous
    )
    assert result["counts"]["international_references"] == 0
    assert result["provenance"][-1]["status"] == "UNAVAILABLE"


@pytest.mark.asyncio
async def test_channel_lookups_are_batched_at_fifty(monkeypatch):
    yt = FakeYouTube()

    async def search(self, _query, *, region, **_kwargs):
        return [_search_row(i, market="br" if region == "BR" else "int") for i in range(105)]

    monkeypatch.setattr(
        "src.infrastructure.trends.youtube_search_provider.SearchProvider.search_strict", search
    )
    result = await service.collect_daily_research(
        yt, channel_id="owner", game="Game", platform="PS5"
    )
    assert [len(batch) for batch in yt.country_batches] == [50, 50, 5, 50, 50, 5]
    assert result["complete"] is True


def test_country_evidence_prefers_declared_country_and_requires_explicit_origin():
    assert (
        service._channel_country_evidence(
            {"snippet": {"country": "PT", "description": "Um canal brasileiro de games"}}
        )["country"]
        == "PT"
    )
    local = service._channel_country_evidence(
        {"snippet": {"description": "Um canal brasileiro de jogos em equipe"}}
    )
    assert local == {
        "country": "BR",
        "status": "SELF_DECLARED",
        "basis": "channels.snippet.description",
        "quote": "canal brasileiro",
    }
    assert (
        service._channel_country_evidence(
            {"snippet": {"description": "Gameplay em português para inscritos no Brasil"}}
        )["country"]
        is None
    )


def test_live_description_uses_confirmed_details_up_to_utf8_limit():
    details = [
        f"Etapa confirmada {index}. " + "A equipe já combinou como vai marcar pontos no mapa, "
        "alternar funções de apoio e avisar quem está chegando pelo rádio. " * 2
        for index in range(32)
    ]
    result = service.build_live_metadata(
        context={
            "game": "Arma Reforger",
            "platform": "PS5",
            "mode": "PvE",
            "campaign": "Operação Aurora",
            "description_details": details,
        },
        research={},
    )
    assert 4500 <= len(result["description"].encode("utf-8")) <= 5000
    assert "Operação Aurora" in result["description"]
    assert "PvE" in result["description"]
    assert "Berto RCSB Plays | J4CKASS" in result["community_call"]
    assert result["description"].endswith(
        result["community_call"] + "\n\n" + " ".join(result["hashtags"])
    )
    assert "#aovivo" in result["hashtags"]
    assert all(tag == tag.lower() for tag in result["hashtags"])


def test_live_metadata_uses_confirmed_context_and_relevant_weighted_terms():
    research = {
        "vidiq": {"used": True},
        "keywords": [
            {"keyword": "Anizay Arma Reforger", "mention_count": 9},
            {"keyword": "Arma Reforger Xbox", "mention_count": 50},
            {"keyword": "Unrelated Horror Game", "mention_count": 1000},
        ],
        "vidiq_research": {
            "keyword_research": {
                "status": "AVAILABLE",
                "result": {"keywords": [{"keyword": "J4CKASS PS5", "volume": 10}]},
            }
        },
    }
    context = {
        "game": "Arma Reforger",
        "platform": "PS5",
        "map": "Anizay",
        "server": "[BR] J4CKASS",
        "hook": "Retomada do objetivo central",
        "reset": True,
    }
    metadata = service.build_live_metadata(context=context, research=research)

    assert "RETOMADA" in metadata["title"].upper()
    assert "ANIZAY" in metadata["description"].upper()
    assert "J4CKASS" in metadata["description"]
    assert "resetado" in metadata["description"]
    assert "<" not in metadata["title"] + metadata["description"]
    assert ">" not in metadata["title"] + metadata["description"]
    assert "Unrelated Horror Game" not in metadata["tags"]
    assert "Arma Reforger Xbox" not in metadata["tags"]
    assert "arma reforger pve" not in metadata["tags"]
    assert "J4CKASS PS5" in metadata["tags"]
    assert len(metadata["title"].encode("utf-8")) <= service.YOUTUBE_TITLE_LIMIT
    assert len(metadata["description"].encode("utf-8")) <= service.YOUTUBE_DESCRIPTION_LIMIT
    assert service._tag_cost(metadata["tags"]) <= service.YOUTUBE_TAGS_LIMIT
    assert "Conflict PvE" not in metadata["description"]


def test_live_metadata_sparse_fallback_has_no_competitor_title_or_padding():
    metadata = service.build_live_metadata(
        context={"game": "Gran Turismo 7", "title": "<script>🎮" * 80},
        research={"keywords": [{"keyword": "Other Game", "mention_count": 100}]},
    )
    assert "<" not in metadata["title"] and ">" not in metadata["title"]
    assert len(metadata["title"].encode("utf-8")) <= 100
    # Unrelated research keywords never leak in, but the matched game profile's
    # own curated tags_base (config/knowledge/series_templates.yaml) always
    # does — those assert no session fact, so sparse context doesn't block them.
    assert metadata["tags"][0] == "Gran Turismo 7"
    # Spec 002 RF-02: genre-neutral niche terms (config niche_layers) are allowed.
    assert set(metadata["tags"]) == {
        "Gran Turismo 7",
        "gt7",
        "ps5 racing",
        "gran turismo gameplay",
        "gameplay brasil",
        "games",
        "geek",
        "nerd",
    }
    assert "Other Game" not in metadata["tags"]
    assert "Other Game" not in metadata["description"]


def test_vidiq_schema_arguments_and_measured_cost_parser():
    args = service._vidiq_arguments(
        {
            "properties": {
                "search_term": {"type": "string"},
                "country_code": {"enum": ["BR", "US"]},
                "language": {"enum": ["en", "pt-BR"]},
                "game": {"type": "string"},
            },
            "required": ["search_term", "country_code"],
        },
        query="Arma Reforger PS5",
        game="Arma Reforger",
        platform="PS5",
    )
    assert args == {
        "search_term": "Arma Reforger PS5",
        "country_code": "BR",
        "language": "pt-BR",
        "game": "Arma Reforger",
    }
    assert service._measured_vidiq_cost({"meta": {"credits_used": 3}}) == 3


def test_selector_does_not_reserve_channels_beyond_remaining_quota():
    now = datetime.now(UTC)
    rows = [_search_row(i, market="br") for i in range(5)]
    for row in rows:
        row.update(channel_country="BR", channel_country_status="DECLARED")
    selected, used = service._select_references(
        rows,
        market="BR",
        channel_id="owner",
        observed_at=now.isoformat(),
        existing=[],
        exclude_channels=set(),
        now=now,
        limit=2,
    )
    assert len(selected) == 2
    assert used == {"br-channel-0", "br-channel-1"}


def test_summarize_can_be_repeated_without_dropping_analytics_or_opt_in_evidence():
    source = {
        "complete": True,
        "analytics": {
            "status": "AVAILABLE",
            "window_days": 28,
            "recent_video_metrics": [{"video_id": "v1", "views": 91}],
        },
        "vidiq": {"status": "AVAILABLE", "used": True, "cost_receipts": [{"charged": 2}]},
        "vidiq_research": {
            "keyword_research": {"status": "AVAILABLE", "keywords": ["Arma Reforger"]}
        },
    }
    once = service.summarize_daily_research(source)
    twice = service.summarize_daily_research(once)
    assert twice["analytics"]["status"] == "AVAILABLE"
    assert twice["analytics"]["recent_video_metrics"] == [{"video_id": "v1", "views": 91}]
    assert twice["vidiq"] == source["vidiq"]
    assert twice["vidiq_research"]["keyword_research"]["keywords"] == ["Arma Reforger"]


@pytest.mark.asyncio
async def test_vidiq_enrichment_keeps_partial_evidence_and_uses_schema_balance(monkeypatch):
    from src.infrastructure.vidiq import mcp_client, settings, vidiq_video_understanding_provider

    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: object())
    monkeypatch.setattr(
        settings,
        "VidIQSettings",
        lambda: SimpleNamespace(
            allow_credit_usage=True,
            max_credits_per_video=10,
            min_credit_reserve=0,
            known_costs={},
        ),
    )

    class FakeTool:
        def __init__(self, name, schema=None):
            self.name = name
            self.input_schema = schema or {
                "properties": {"query": {}, "region": {"enum": ["BR", "US"]}}
            }

    class FakeClient:
        def __init__(self, *_args):
            self.calls = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def list_tools(self):
            return [
                FakeTool("balance"),
                FakeTool(
                    "keywords",
                    {"properties": {"search_term": {}, "country_code": {"enum": ["BR", "US"]}}},
                ),
                FakeTool("trending"),
                FakeTool("outliers"),
            ]

        def capabilities(self):
            return SimpleNamespace(
                resolve=lambda capability: {
                    "balance": "balance",
                    "keyword_research": "keywords",
                    "trending_videos": "trending",
                    "outliers": "outliers",
                }.get(capability)
            )

        async def call_tool(self, name, args):
            self.calls.append((name, args))
            if name == "outliers":
                raise RuntimeError("partial failure")
            return SimpleNamespace(
                data={"keywords": [{"keyword": "Arma Reforger"}]}, is_error=False
            )

    client_holder = {}

    def client_factory(*args):
        client_holder["client"] = FakeClient(*args)
        return client_holder["client"]

    monkeypatch.setattr(mcp_client, "VidIQMcpClient", client_factory)
    monkeypatch.setattr(vidiq_video_understanding_provider, "extract_balance", lambda _parsed: 9)
    previous = {
        "vidiq": {
            "status": "PARTIAL",
            "used": True,
            "cost_receipts": [{"tool": "keywords", "charged": 2, "status": "called"}],
        },
        "vidiq_research": {
            "keyword_research": {"status": "AVAILABLE", "result": {"keywords": ["prior"]}}
        },
    }
    result = await service.enrich_daily_research(previous, game="Arma Reforger", platform="PS5")

    calls = client_holder["client"].calls
    assert [name for name, _ in calls] == ["balance", "trending", "outliers"]
    assert calls[1][1] == {"query": "Arma Reforger PS5", "region": "BR"}
    assert result["vidiq"]["balance"] == {
        "status": "MEASURED",
        "value": 9,
        "tool": "balance",
        "observed_at": result["vidiq"]["balance"]["observed_at"],
    }
    assert result["vidiq_research"]["keyword_research"]["result"]["keywords"] == ["prior"]
    assert result["vidiq_research"]["trending_videos"]["status"] == "AVAILABLE"
    assert result["vidiq_research"]["outliers"]["status"] == "ERROR"
    assert result["vidiq"]["cost_receipts"][0]["tool"] == "keywords"
    assert result["vidiq"]["status"] == "AVAILABLE"


def test_live_hashtags_follow_the_niche_in_lowercase_regardless_of_mode():
    result = service.build_live_metadata(
        context={"game": "Arma Reforger", "platform": "PS5", "mode": "PvE"}, research={}
    )
    for tag in ("#armareforger", "#arma", "#armareforgergameplay", "#milsim", "#gaming"):
        assert tag in result["hashtags"]
    assert all(tag == tag.lower() for tag in result["hashtags"])
    # Spec 006 (owner order 2026-12-05): reach hashtags of neighbouring games enter.
    assert {"#arma3", "#squad", "#arma4"} <= set(result["hashtags"])
    assert "#hellletloose" not in result["hashtags"]
    assert len(result["hashtags"]) <= 15


def test_live_tags_carry_the_fixed_niche_list_without_dropping_the_map_names():
    result = service.build_live_metadata(
        context={"game": "Arma Reforger", "platform": "PS5", "map": "Texas"}, research={}
    )
    for tag in ("simulação de guerra", "arma 3", "squad", "arma reforger gameplay"):
        assert tag in result["tags"]
    for tag in ("texas border", "arma reforger texas border", "arma reforger ps5"):
        assert tag in result["tags"]
    cost = sum(len(t) + (2 if " " in t else 0) for t in result["tags"]) + len(result["tags"]) - 1
    assert cost <= service.YOUTUBE_TAGS_LIMIT


def test_live_tags_use_community_names_of_the_map_and_stay_in_budget():
    result = service.build_live_metadata(
        context={"game": "Arma Reforger", "platform": "PS5", "map": "Texas"}, research={}
    )
    for tag in ("texas border", "arma reforger texas border", "texas border map"):
        assert tag in result["tags"]
    cost = sum(len(t) + (2 if " " in t else 0) for t in result["tags"]) + len(result["tags"]) - 1
    assert cost <= service.YOUTUBE_TAGS_LIMIT


def test_question_hook_is_not_a_tag_and_has_no_double_punctuation():
    result = service.build_live_metadata(
        context={
            "game": "Arma Reforger",
            "platform": "PS5",
            "map": "Texas",
            "hook": "O que nos espera na fronteira do Texas?",
        },
        research={},
    )
    assert result["title"].startswith("O que nos espera na fronteira do Texas? |")
    assert not any("?" in tag for tag in result["tags"])
    assert "?." not in result["description"]


def test_live_long_description_crossplay_claim_requires_confirmed_server():
    context = {
        "channel_id": "UC6nfEaEIdeBvJzt_jTfE0Dw",
        "game": "Arma Reforger",
        "platform": "PS5",
        "mode": "PvE",
        "server": "[BR] J4CKASS MISSIONS [PVE]",
    }
    result = service.build_live_metadata(context=context, research={})
    description = result["description"]
    assert "SOBRE ESTA TRANSMISSÃO" in description
    assert "crossplay" not in description.casefold()
    assert "Xbox" not in description
    assert "a transmissão é PS5, direto do console." in description

    result = service.build_live_metadata(
        context={**context, "server": "[BR] J4CKASS MISSIONS [PVE][CROSSPLAY]"},
        research={},
    )
    description = result["description"]
    assert "o servidor tem crossplay" in description
    assert "crossplay ativo entre PlayStation, Xbox e PC" in description
    assert "gameplay de PS5, direto do console" in description
