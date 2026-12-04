import pytest

from src.application.services.daily_session_store import DailySessionError
from src.interfaces.cli.daily_commands import parse_order

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "phrase",
    ["live finalizada", "Live finalizada.", "a live finalizada", "live finalizou", "finalizei a live"],
)
def test_finish_synonyms(phrase):
    assert parse_order(phrase)[0] == "finish"


@pytest.mark.parametrize(
    "phrase",
    [
        f"otimizar o video {VID}",
        f"otimizar o vídeo https://www.youtube.com/watch?v={VID}&t=5s",
        f"otimizar o vídeo https://youtu.be/{VID}?si=abc",
        f"Otimizar o vídeo https://youtube.com/shorts/{VID}",
        f"otimizar o vídeo https://www.youtube.com/live/{VID}?feature=share",
        f"otimizacao maxima do video {VID}",
    ],
)
def test_optimize_extracts_video_id(phrase):
    action, _, updates = parse_order(phrase)
    assert action == "optimize"
    assert updates["video_id"] == VID


@pytest.mark.parametrize(
    "phrase",
    ["otimizar o vídeo", "otimizar o vídeo curto", "otimizar o vídeo https://example.com/watch?v=" + VID],
)
def test_optimize_rejects_invalid_target(phrase):
    with pytest.raises(DailySessionError):
        parse_order(phrase)


def test_existing_orders_unchanged():
    assert parse_order("preparar a live")[0] == "prepare"
    assert parse_order("live ativa")[0] == "activate"
    assert parse_order("publicar")[0] == "publish"
    assert parse_order("preparar os shorts e os cortes")[:2] == ("media", ("shorts", "cuts"))


@pytest.mark.parametrize(
    "phrase",
    [
        "o cenário de hoje é Guerra urbana em Manhattan, tomando o porto.",
        "O cenario de hoje e Guerra urbana em Manhattan, tomando o porto",
        "cenário de hoje é Guerra urbana em Manhattan, tomando o porto",
    ],
)
def test_scenario_order_keeps_original_text(phrase):
    action, _, updates = parse_order(phrase)
    assert action == "context"
    assert updates == {"scenario": "Guerra urbana em Manhattan, tomando o porto"}


def test_owner_segments_parse_and_validate():
    from src.interfaces.cli.daily_commands import parse_segments

    assert parse_segments(("01:12:30-01:13:20", "5:00-5:45", "90-130")) == [
        {"start_s": 4350.0, "end_s": 4400.0},
        {"start_s": 300.0, "end_s": 345.0},
        {"start_s": 90.0, "end_s": 130.0},
    ]
    for bad in ("01:00-00:59", "10-12", "00:00-03:01", "1:2:3:4-5", "abc"):
        with pytest.raises(DailySessionError):
            parse_segments((bad,))


def test_owner_cuts_parse_montages_and_enforce_bounds():
    from src.interfaces.cli.daily_commands import parse_cuts

    assert parse_cuts(("10:00-16:00", "20:00-22:00,30:00-32:00")) == [
        [{"start_s": 600.0, "end_s": 960.0}],
        [{"start_s": 1200.0, "end_s": 1320.0}, {"start_s": 1800.0, "end_s": 1920.0}],
    ]
    for bad in ("10:00-12:00", "10:00-30:00", "10:00-16:00,12:00-18:00", "16:00-10:00", ",", "abc"):
        with pytest.raises(DailySessionError):
            parse_cuts((bad,))


def test_owner_gameplay_montage_needs_twenty_to_twenty_five_minutes():
    from src.application.services.daily_media_limits import GAMEPLAY_MAX, GAMEPLAY_MIN
    from src.interfaces.cli.daily_commands import parse_cuts

    ok = "10:00-20:00,30:00-42:00"  # 22 minutes
    assert len(parse_cuts((ok,), minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay")[0]) == 2
    for bad in ("10:00-20:00", "10:00-40:00"):
        with pytest.raises(DailySessionError):
            parse_cuts((bad,), minimum=GAMEPLAY_MIN, maximum=GAMEPLAY_MAX, label="gameplay")
