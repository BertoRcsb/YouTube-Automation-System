from src.application.services.daily_editorial import (
    build_editorial_description,
    format_duration,
    pick_own_videos,
)
from src.application.services.daily_research import build_live_metadata

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"


def _history():
    rows = []
    for i, minutes in enumerate((2, 12, 41, 95, 127, 180, 220)):
        rows.append({
            "video_id": f"vid{i:08d}"[-11:].ljust(11, "x"),
            "title": f"Arma Reforger PS5 noite {i}",
            "duration_seconds": minutes * 60 + 5,
            "privacy_status": "public",
            "published_at": f"2026-11-{10 + i}T00:00:00Z",
        })
    rows.append({"video_id": "privatevid1", "title": "Arma Reforger privado", "duration_seconds": 999,
                 "privacy_status": "private"})
    rows.append({"video_id": "otherthing1", "title": "Gran Turismo 7", "duration_seconds": 999,
                 "privacy_status": "public"})
    return rows


def test_pick_own_videos_is_public_game_related_and_spread():
    picked = pick_own_videos(_history(), "Arma Reforger", limit=4)
    assert len(picked) == 4
    ids = {v["video_id"] for v in picked}
    assert "privatevid1" not in ids and "otherthing1" not in ids
    durations = [v["duration_seconds"] for v in picked]
    assert durations == sorted(durations) and durations[0] < 300 and durations[-1] > 10_000


def test_format_duration():
    assert format_duration(312) == "5min12s"
    assert format_duration(7430) == "2h03min50s"


def test_editorial_sections_cta_and_limit():
    own = pick_own_videos(_history(), "Arma Reforger")
    details = ["Paragrafo confirmado " + "texto longo " * 25 for _ in range(2)]
    text = build_editorial_description(
        display_game="Arma Reforger", platform="PS5", map_name="Everon", campaign="", mode="PvE",
        server="J4CKASS", hook="", details=details, own_videos=own, search_terms=["Arma Reforger PS5"],
        hashtags=["#armareforger", "#ps5"], channel_id=CHANNEL,
        community_call="Curtiu a live? Deixe o like.", limit=5000,
    )
    assert len(text.encode()) <= 5000
    for heading in ("DE ONDE A GENTE VEIO", "PRA QUEM ESTÁ CHEGANDO AGORA", "MAIS DO BERTO RCSB PLAYS"):
        assert heading in text
    assert text.rstrip().endswith("#armareforger #ps5")
    assert f"{CHANNEL}/streams" in text
    assert text.count("youtube.com/watch?v=") == len(own)
    assert "Everon" in text and "Mapa confirmado" in text


def test_dropping_never_cuts_mid_paragraph_and_keeps_footer():
    text = build_editorial_description(
        display_game="Jogo", platform="PS5", map_name="", campaign="", mode="PvE", server="", hook="",
        details=["x " * 1200], own_videos=[], search_terms=[], hashtags=["#a"], channel_id=CHANNEL,
        community_call="CTA final.", limit=3000,
    )
    assert len(text.encode()) <= 3000 + 2500  # details are never dropped, only optional sections
    assert text.rstrip().endswith("CTA final.\n\n#a")


def test_build_live_metadata_uses_editorial_when_history_exists_and_legacy_otherwise():
    context = {"game": "Arma Reforger", "platform": "PS5", "map": "Nova York", "mode": "PvE", "server": "J4CKASS"}
    research = {"own_history": _history(), "channel_id": CHANNEL, "keywords": []}
    meta = build_live_metadata(context=context, research=research)
    assert "DE ONDE A GENTE VEIO" in meta["description"]
    assert len(meta["description"].encode()) <= 5000
    legacy = build_live_metadata(context={**context, "description_style": "legacy"}, research=research)
    assert "DE ONDE A GENTE VEIO" not in legacy["description"]
    no_history = build_live_metadata(context=context, research={"keywords": []})
    assert "DE ONDE A GENTE VEIO" not in no_history["description"]


def test_question_hook_keeps_single_punctuation_in_the_opening():
    from src.application.services.daily_editorial import build_editorial_description

    text = build_editorial_description(
        display_game="Arma Reforger", platform="PS5", map_name="Texas", campaign="", mode="",
        server="", hook="O que nos espera na fronteira do Texas?", details=["Fato confirmado."],
        own_videos=[], search_terms=["arma reforger ps5"], hashtags=["#armareforger"],
        channel_id="UC123", community_call="Curtiu a live?", limit=5000,
    )
    assert "O que nos espera na fronteira do Texas?" in text
    assert "?." not in text
