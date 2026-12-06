from src.application.services.daily_research import _tag_cost, build_live_metadata
from src.application.services.daily_seo import build_media_metadata


def test_media_uses_fact_and_speech_without_inventing_action():
    title, description, tags = build_media_metadata(
        game="Arma Reforger",
        moment={
            "factual_summary": "Travessia da ponte",
            "transcript_evidence": [{"text": "Vamos pela ponte"}],
        },
        research={"keywords": [{"keyword": "ponte"}, {"keyword": "Arma Reforger sniper"}]},
        kind="shorts",
    )
    assert "Travessia da ponte" in title
    assert "Vamos pela ponte" in description
    assert "Berto RCSB Plays | J4CKASS" in description
    assert "comentário" in description
    assert "ponte" in tags and "Arma Reforger sniper" not in tags
    assert _tag_cost(tags) <= 500


def test_sparse_and_utf8_evidence_are_bounded_without_padding():
    assert build_media_metadata(game="Jogo", moment={}, research={}, kind="cuts") == ("", "", [])
    _, short, _ = build_media_metadata(
        game="Jogo", moment={"transcript_evidence": [{"text": "Olá"}]}, research={}, kind="cuts"
    )
    assert len(short.encode()) < 4500
    rows = [{"text": f"Fala {i}: " + "ação e estratégia em equipe. " * 5} for i in range(60)]
    title, description, _ = build_media_metadata(
        game="Jogo", moment={"transcript_evidence": rows}, research={}, kind="cuts"
    )
    assert len(title.encode()) <= 100
    assert 4500 <= len(description.encode()) <= 5000
    assert description.count("“") == description.count("”")
    assert description.endswith("canal.")


def test_vidiq_requires_explicit_use_for_live_and_media():
    research = {"vidiq_research": {"keywords": ["Jogo mapa"]}}
    context = {"game": "Jogo", "map": "mapa"}
    moment = {"factual_summary": "mapa"}
    assert "Jogo mapa" not in build_live_metadata(context=context, research=research)["tags"]
    assert (
        "Jogo mapa"
        not in build_media_metadata(game="Jogo", moment=moment, research=research, kind="cuts")[2]
    )
    research["vidiq"] = {"used": True}
    assert "Jogo mapa" in build_live_metadata(context=context, research=research)["tags"]
    assert (
        "Jogo mapa"
        in build_media_metadata(game="Jogo", moment=moment, research=research, kind="cuts")[2]
    )


def test_derivatives_carry_the_niche_tags_without_content_evidence():
    # Spec 006 RF-03: the fixed niche list enters even when the scene never says the words.
    _, _, tags = build_media_metadata(
        game="Arma Reforger",
        moment={"factual_summary": "Travessia da ponte"},
        research={"keywords": [{"keyword": "Arma Reforger sniper"}]},
        kind="cuts",
    )
    for tag in ("arma 3", "squad", "simulação de guerra", "arma reforger conflito moderno"):
        assert tag in tags
    assert "Arma Reforger sniper" not in tags  # the evidence filter still holds for research terms
    assert _tag_cost(tags) <= 500


def test_cut_title_is_hook_then_game_and_short_title_ends_with_niche_hashtags():
    moment = {"factual_summary": "Travessia da ponte sob fogo"}
    cut, _, _ = build_media_metadata(game="Arma Reforger", moment=moment, research={}, kind="cuts")
    assert cut == "Travessia da ponte sob fogo | Arma Reforger"
    short, _, _ = build_media_metadata(game="Arma Reforger", moment=moment, research={}, kind="shorts")
    assert short == "Travessia da ponte sob fogo #armareforger #gaming #milsim #ps5"
    long_moment = {"factual_summary": "Avanço lento pela estrada de terra até a base inimiga " * 3}
    long_short, _, _ = build_media_metadata(
        game="Arma Reforger", moment=long_moment, research={}, kind="shorts"
    )
    assert len(long_short.encode()) <= 100 and "#armareforger" in long_short
    other, _, _ = build_media_metadata(game="Jogo", moment=moment, research={}, kind="shorts")
    assert other == "Travessia da ponte sob fogo | Jogo"
