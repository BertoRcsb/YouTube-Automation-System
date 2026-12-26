"""Spec 016: the channel profile drives brand, platform, post-live and cover mode."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from PIL import Image

from src.application.services import channel_profile
from src.application.services.channel_profile import (
    ChannelProfileError,
    expected_channel_id,
    load_channel_profile,
)

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "config" / "channels" / "berto-rcsb-plays.yaml"
EXAMPLE = ROOT / "config" / "channel.example.yaml"


def _profile(tmp_path: Path, monkeypatch, **overrides) -> Path:
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data["canal"].update(overrides.get("canal", {}))
    data["live"].update(overrides.get("live", {}))
    data["thumbnail"].update(overrides.get("thumbnail", {}))
    path = tmp_path / "channel.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("CHANNEL_PROFILE", str(path))
    channel_profile._load_cached.cache_clear()
    return path


@pytest.fixture(autouse=True)
def _clear_cache():
    channel_profile._load_cached.cache_clear()
    yield
    channel_profile._load_cached.cache_clear()


def test_reference_profile_keeps_the_owner_brand():
    profile = load_channel_profile()
    assert profile.signature_upper == "BERTO RCSB PLAYS | J4CKASS"
    assert profile.platform == "PS5"
    assert profile.post_live_formats == ("shorts",)


def test_example_profile_is_a_pc_creator_with_three_formats(monkeypatch):
    monkeypatch.setenv("CHANNEL_PROFILE", str(EXAMPLE))
    profile = load_channel_profile()
    assert profile.platform == "PC"
    assert profile.post_live_formats == ("shorts", "cuts", "gameplay")
    assert profile.thumbnail_mode == "prompt_epico"
    assert "J4CKASS" not in profile.signature


def test_no_hidden_fallback_to_someone_elses_channel(tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_EXPECTED_CHANNEL_ID", raising=False)
    _profile(tmp_path, monkeypatch, canal={"nome": "Canal Teste", "id": ""})
    with pytest.raises(ChannelProfileError, match="configurar"):
        expected_channel_id()
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", "UCteste")
    assert expected_channel_id() == "UCteste"


def test_pc_profile_series_has_no_playstation_and_owner_profile_is_unchanged(tmp_path, monkeypatch):
    from src.application.services.series_templates import SeriesTemplates

    owner = SeriesTemplates.load().games["arma_reforger"]
    shipped = yaml.safe_load(REFERENCE.read_text(encoding="utf-8"))["series"]["arma_reforger"]
    assert owner == shipped

    _profile(tmp_path, monkeypatch, canal={"nome": "Esquadrão Alfa"}, live={"plataforma": "PC"})
    arma = SeriesTemplates.load().games["arma_reforger"]
    text = yaml.safe_dump(arma, allow_unicode=True)
    assert "PS5" not in text and "PlayStation" not in text and "J4CKASS" not in text
    assert "<<" not in text
    assert arma["live_title_patterns"][0].startswith("ARMA REFORGER PC AO VIVO")
    assert "ESQUADRÃO ALFA" in arma["live_description_template"]


def test_post_live_follows_the_profile(tmp_path, monkeypatch):
    from src.application.services.publication_schedule import post_live_policy

    assert post_live_policy()["formats"] == ("shorts",)
    monkeypatch.setenv("CHANNEL_PROFILE", str(EXAMPLE))
    assert post_live_policy()["formats"] == ("shorts", "cuts", "gameplay")


def test_epic_prompt_uses_platform_biome_and_brand(tmp_path, monkeypatch):
    from src.application.services import daily_epic_prompt as epic

    _profile(tmp_path, monkeypatch, canal={"nome": "Esquadrão Alfa"}, live={"plataforma": "PC"})
    copy = {
        "cena": "o esquadrão invade a vila",
        "clima": "noite",
        "linha1": "A VILA",
        "linha2": "CAIU",
        "linha3": "AO VIVO",
    }
    snow = epic.build_epic_prompt(copy, {"scenario": "Neve em Arland", "game": "Arma Reforger"})
    assert "no PC" in snow and "PS5" not in snow and "PlayStation" not in snow
    assert "ESQUADRÃO ALFA" in snow
    assert epic.biome({"scenario": "Neve em Arland"}) == "inverno"
    middle_east = {"scenario": "Combate no Oriente Médio"}
    assert epic.biome(middle_east) == "oriente_medio"
    prompt = epic.build_epic_prompt(copy, middle_east, own_image="meu_desenho.png")
    assert "adobe" in prompt and "vilas europeias" not in prompt
    assert "meu_desenho.png" in prompt


def test_cover_fit_turns_a_chatgpt_image_into_a_youtube_cover(tmp_path):
    from src.application.services.daily_cover_fit import fit_cover, is_upload_ready

    source = tmp_path / "chatgpt.webp"
    Image.new("RGB", (1536, 1024), (40, 60, 80)).save(source, "WEBP")
    fitted = fit_cover(source, tmp_path / "out")
    assert fitted != source and is_upload_ready(fitted)
    with Image.open(fitted) as image:
        assert image.size == (1280, 720) and image.format == "JPEG"
    ready = tmp_path / "ready.jpg"
    Image.new("RGB", (1280, 720)).save(ready, "JPEG")
    assert fit_cover(ready, tmp_path / "out") == ready


def test_configurar_perfil_writes_profile_and_env(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from src.interfaces.cli import setup_commands

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "channel.example.yaml").write_text(
        EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / ".env.example").write_text(
        (ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.delenv("CHANNEL_PROFILE", raising=False)
    art = tmp_path / "desenho.png"
    Image.new("RGB", (800, 800)).save(art)
    result = CliRunner().invoke(
        setup_commands.configurar,
        [
            "perfil",
            "--nome",
            "Esquadrão Alfa",
            "--plataforma",
            "pc",
            "--comunidade",
            "Alfa",
            "--thumbnail",
            "imagem_propria",
            "--imagem",
            str(art),
            "--pos-live",
            "shorts,gameplay",
        ],
    )
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((tmp_path / "config" / "channel.yaml").read_text(encoding="utf-8"))
    assert data["canal"]["nome"] == "Esquadrão Alfa" and data["live"]["plataforma"] == "PC"
    assert data["thumbnail"] == {
        "modo": "imagem_propria",
        "imagem_propria": "assets/minha_thumbnail/desenho.png",
        "capa_fixa": "",
    }
    assert data["pos_live"]["formatos"] == ["shorts", "gameplay"]
    assert (tmp_path / "assets" / "minha_thumbnail" / "desenho.png").is_file()
    assert (tmp_path / ".env").is_file()


def test_set_env_value_replaces_commented_keys(tmp_path):
    from src.interfaces.cli.setup_commands import set_env_value

    env = tmp_path / ".env"
    env.write_text("A=1\n# YOUTUBE_EXPECTED_CHANNEL_ID=\nB=2\n", encoding="utf-8")
    set_env_value("YOUTUBE_EXPECTED_CHANNEL_ID", "UCx", env)
    set_env_value("NOVA", "v", env)
    assert env.read_text(encoding="utf-8") == "A=1\nYOUTUBE_EXPECTED_CHANNEL_ID=UCx\nB=2\nNOVA=v\n"


def test_reference_profile_has_no_thumbnail_style():
    """Spec 018 (T16): without thumbnail.estilo the cover is the approved style, as before."""
    assert load_channel_profile().thumbnail_style is None


def test_thumbnail_estilo_estudo_018_is_read(tmp_path, monkeypatch):
    _profile(tmp_path, monkeypatch, thumbnail={"estilo": "estudo_018"})
    assert load_channel_profile().thumbnail_style == "estudo_018"


def test_thumbnail_estilo_desconhecido_falha(tmp_path, monkeypatch):
    _profile(tmp_path, monkeypatch, thumbnail={"estilo": "outro"})
    with pytest.raises(ChannelProfileError, match="thumbnail.estilo"):
        load_channel_profile()
