"""Spec 002 RF-04 (CA-03): human live titles ranked by the channel's own shapes."""

from src.application.services.daily_title import build_live_title, gate, shape_ranking

GAME = "Arma Reforger"
PATTERN = ["ARMA REFORGER PS5 AO VIVO | {hook} 🇧🇷"]
OWN = [
    {
        "title": "O QUE NOS ESPERA EM KOLGUYEV? | Arma Reforger PS5 AO VIVO",
        "views": 123,
        "published_at": "2026-11-30",
    },
    {
        "title": "De volta a Anizay com o J4CKASS | Arma Reforger no PS5 ao vivo",
        "views": 128,
        "published_at": "2026-11-25",
    },
    {
        "title": "ARMA REFORGER PS5 AO VIVO | NOVA CAMPANHA EM EVERON NA NEVE 🇧🇷",
        "views": 40,
        "published_at": "2026-11-29",
    },
    {
        "title": "ARMA REFORGER PS5 AO VIVO | MILSIM PvE NO SERVIDOR BR 🇧🇷",
        "views": 90,
        "published_at": "2026-11-20",
    },
    {"title": "Que tirão! #shorts", "views": 7, "published_at": "2026-11-21"},
]


def test_hook_first_wins_when_it_performed_better_on_the_channel():
    assert shape_ranking(OWN, GAME)[0] == "hook_first"
    out = build_live_title(
        context={"campaign": "Guerra urbana em Manhattan", "map": "Nova York", "server": "J4CKASS"},
        display_game=GAME,
        platform="PS5",
        series_patterns=PATTERN,
        own_history=OWN,
    )
    assert out["title"] == "Guerra urbana em Manhattan | Arma Reforger PS5 AO VIVO"
    assert out["title_gate"] is True


def test_bare_series_template_with_only_the_map_is_rejected():
    assert "template sem diferencial" in gate(
        "ARMA REFORGER PS5 AO VIVO | Nova York 🇧🇷",
        game=GAME,
        map_name="Nova York",
        mode="",
        recent=[],
    )
    out = build_live_title(
        context={"map": "Nova York", "server": "J4CKASS"},
        display_game=GAME,
        platform="PS5",
        series_patterns=PATTERN,
        own_history=OWN,
    )
    assert out["title"] == "Em Nova York com o J4CKASS | Arma Reforger no PS5 ao vivo"


def test_repeating_a_recent_live_is_rejected():
    reasons = gate(
        "ARMA REFORGER PS5 AO VIVO | MILSIM PvE NO SERVIDOR BR 🇧🇷",
        game=GAME,
        map_name="",
        mode="",
        recent=[OWN[3]["title"]],
    )
    assert "repete live recente" in reasons


def test_pve_session_never_promises_pvp_in_the_title():
    """CA-13."""
    assert "promete PvP numa sessão PvE" in gate(
        "PVP pesado | Arma Reforger PS5 AO VIVO", game=GAME, map_name="", mode="PvE", recent=[]
    )


def test_scenario_clause_and_fallback_warning():
    out = build_live_title(
        context={"scenario": "Tomar o porto de Manhattan. Depois, a ponte."},
        display_game=GAME,
        platform="PS5",
        series_patterns=PATTERN,
        own_history=OWN,
    )
    assert out["title"].startswith("Tomar o porto de Manhattan | ")
    none = build_live_title(
        context={}, display_game=GAME, platform="PS5", series_patterns=PATTERN, own_history=OWN
    )
    assert none["title_gate"] is False and none["title_source"] == "template"


def test_question_hook_keeps_its_question_mark_in_the_title():
    out = build_live_title(
        context={"hook": "O que nos espera na fronteira do Texas?", "map": "Texas"},
        display_game=GAME,
        platform="PS5",
        series_patterns=PATTERN,
        own_history=OWN,
    )
    assert out["title"] == "O que nos espera na fronteira do Texas? | Arma Reforger PS5 AO VIVO"
    assert out["title_gate"] is True


def test_niche_title_check_is_advisory_and_names_what_is_missing():
    from src.application.services.daily_title import niche_title_check

    assert niche_title_check("Defendi a base SOZINHO | Arma Reforger", game=GAME, kind="cuts") == []
    reasons = niche_title_check(
        "Arma Reforger | A mira acompanha um inimigo", game=GAME, kind="cuts"
    )
    assert reasons == ["sem primeira pessoa", "sem palavra em caixa alta", "sem o jogo no fim"]
    assert (
        niche_title_check(
            "Essa explosão ESTOUROU do meu lado! #armareforger #gaming", game=GAME, kind="shorts"
        )
        == []
    )
    assert "sem a hashtag do jogo" in niche_title_check("Corri MUITO", game=GAME, kind="shorts")
    assert "mais de 70 caracteres" in niche_title_check(
        "Entramos na vila de noite e ninguém esperava o que veio DEPOIS disso | Arma Reforger",
        game=GAME,
        kind="gameplay",
    )
