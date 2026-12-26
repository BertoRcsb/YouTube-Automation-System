"""Spec 002 RF-09: simple Short cover from the Short's own sharpest frame."""

import shutil
import subprocess
from types import SimpleNamespace

import pytest
from PIL import Image

from src.application.services import daily_short_cover, natural_text
from src.application.services.daily_short_cover import (
    _cover_headline,
    _short_headline,
    make_short_cover,
)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
def test_cover_is_vertical_jpeg_under_limit_with_hash(tmp_path):
    video = tmp_path / "short.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1080x1920:rate=30:duration=4",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
    )
    cover = make_short_cover(
        video, tmp_path / "covers" / "c.jpg", title="Granada no telhado! #shorts"
    )
    image = Image.open(cover["path"])
    assert image.size == (1080, 1920) and image.format == "JPEG"
    assert cover["valid"] is True and len(cover["sha256"]) == 64
    assert 0 < cover["frame_seconds"] < 4
    assert cover["headline"] == "GRANADA NO TELHADO!"


def test_headline_drops_hashtags_and_never_cuts_words():
    assert _short_headline("O inimigo cruzou o descampado em Anizay | Arma Reforger PS5") == (
        "O INIMIGO CRUZOU O"
    )


def test_label_title_gets_a_human_headline_from_the_event_bank():
    headline = _cover_headline("Explosão observada no jogo | Arma Reforger", event="EXPLOSION")
    assert headline == headline.upper()
    assert headline.lower() in {p.lower() for p in natural_text.HUMAN_BANK["EXPLOSION"]}
    assert "OBSERVADA" not in headline


def test_natural_short_title_keeps_its_own_headline():
    assert _cover_headline("Granada no telhado! #shorts") == "GRANADA NO TELHADO!"


def test_long_title_uses_a_short_bank_phrase():
    title = "Essa explosão quase me pegou mesmo porque a equipe inteira ficou parada no meio da rua #armareforger"
    headline = _cover_headline(title, event="EXPLOSION")
    assert len(headline.split()) <= 6
    assert headline.lower() in {p.lower() for p in natural_text.HUMAN_BANK["EXPLOSION"]}


def test_cover_headline_is_stable_for_the_same_title():
    title = "Pior curva da minha vida #armareforger"
    assert _cover_headline(title, event="HUMOR") == _cover_headline(title, event="HUMOR")


def test_explicit_headline_from_the_caller_is_used_as_given(tmp_path, monkeypatch):
    monkeypatch.setattr(
        daily_short_cover.FFProbeWrapper,
        "probe_video",
        classmethod(lambda cls, _path: SimpleNamespace(duration_seconds=4.0)),
    )
    monkeypatch.setattr(
        daily_short_cover,
        "_frame_at",
        lambda _video, _s: Image.new("RGB", (1080, 1920), (40, 40, 40)),
    )
    cover = make_short_cover(
        tmp_path / "x.mp4",
        tmp_path / "covers" / "c.jpg",
        title="Explosão observada no jogo | Arma Reforger",
        headline="Letreiro do chamador",
    )
    assert cover["headline"] == "Letreiro do chamador"
    assert Image.open(cover["path"]).size == (1080, 1920)


def _bank_upper() -> set[str]:
    return {p.upper() for group in natural_text.HUMAN_BANK.values() for p in group}


def test_natural_title_over_26_chars_breaks_into_two_whole_lines():
    title = "Caímos na vala sem ninguém ver #armareforger"
    lines = daily_short_cover._cover_lines(title)
    assert lines == ["CAÍMOS NA VALA", "SEM NINGUÉM VER"]
    assert all(len(line) <= 26 for line in lines)


def test_two_line_break_is_balanced_and_never_leaves_a_lone_word():
    lines = daily_short_cover._split_lines("ISSO NÃO ESTAVA NO PLANO MESMO")
    assert lines == ["ISSO NÃO ESTAVA", "NO PLANO MESMO"]
    assert all(len(line.split()) > 1 for line in lines)
    # A word longer than a line gives no split at all.
    assert daily_short_cover._split_lines("AAAAAAAAAAAAAAAAAAAAAAAAAAAA BBB") is None


def test_word_longer_than_a_line_falls_back_to_the_bank():
    lines = daily_short_cover._cover_lines("Supercalifragilisticoespialidoso chegou agora")
    assert len(lines) == 1 and lines[0] in _bank_upper()


def test_title_that_does_not_fit_two_lines_uses_a_bank_phrase():
    # Six natural words, but three 20-letter words need three lines at 26 characters.
    title = "aaaaaaaaaaaaaaaaaaaa bbbbbbbbbbbbbbbbbbbb cccccccccccccccccccc"
    lines = daily_short_cover._cover_lines(title, event="COMBAT")
    assert len(lines) == 1 and lines[0] in _bank_upper()


def test_bank_lines_always_fit_one_line_and_pass_the_cover_check():
    for event in natural_text.HUMAN_BANK:
        line = daily_short_cover._bank_line(event, "chave")
        assert len(line) <= 26
        assert natural_text.check_natural(line, "capa") == []


def test_no_cover_ends_in_the_middle_of_a_sentence():
    titles = [
        "Essa explosão quase me pegou! #armareforger",
        "Isso não estava no plano | Arma Reforger",
        "Caímos na vala sem ninguém ver #armareforger",
        "Explosão observada no jogo | Arma Reforger",
        "Granada no telhado! #shorts",
        "Ninguém avisou que era perto! #armareforger",
    ]
    for title in titles:
        for event in (None, *natural_text.HUMAN_BANK):
            text = " ".join(daily_short_cover._cover_lines(title, event=event))
            assert len(text) > 0
            assert (
                text in _bank_upper()
                or text
                == " ".join(w for w in title.split("|")[0].split() if not w.startswith("#")).upper()
            ), (title, event, text)


def test_two_line_cover_is_drawn_and_reports_the_joined_text(tmp_path, monkeypatch):
    monkeypatch.setattr(
        daily_short_cover.FFProbeWrapper,
        "probe_video",
        classmethod(lambda cls, _path: SimpleNamespace(duration_seconds=4.0)),
    )
    monkeypatch.setattr(
        daily_short_cover,
        "_frame_at",
        lambda _video, _s: Image.new("RGB", (1080, 1920), (40, 40, 40)),
    )
    cover = make_short_cover(
        tmp_path / "x.mp4",
        tmp_path / "covers" / "c.jpg",
        title="Caímos na vala sem ninguém ver #armareforger",
    )
    assert cover["headline"] == "CAÍMOS NA VALA SEM NINGUÉM VER"
    assert Image.open(cover["path"]).size == (1080, 1920)
