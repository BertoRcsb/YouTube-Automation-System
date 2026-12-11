"""Tests for thumbnail market study (visual profile, study, hints). No network: fake fetch."""

from __future__ import annotations

import io
import json
import re
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw

from src.application.services.learning.ledger_store import write_json_atomic
from src.application.services.thumb_market import (
    study_thumbnails,
    thumb_hints,
    visual_profile,
)

TODAY = date(2026, 12, 11)


def _png(img: Image.Image) -> bytes:
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return buffer.getvalue()


def _plain(color: tuple[int, int, int]) -> bytes:
    return _png(Image.new("RGB", (640, 360), color))


def _text_top(background: tuple[int, int, int] = (20, 20, 20)) -> bytes:
    """Bloco branco grosso no terço superior, simulando letreiro grande."""
    img = Image.new("RGB", (640, 360), background)
    draw = ImageDraw.Draw(img)
    for x in range(40, 600, 40):
        draw.rectangle([x, 20, x + 20, 120], fill=(255, 255, 255))
    return _png(img)


def _no_text(background: tuple[int, int, int] = (20, 20, 20)) -> bytes:
    return _plain(background)


def _outlier(url: str, n: int = 0) -> dict:
    return {"titulo": f"video {n}", "canal": "canal", "url": url}


def _fake_fetch(table: dict[str, bytes]):
    def fetch(url: str) -> bytes | None:
        if not url.startswith("https://i.ytimg.com/"):
            raise ValueError("thumbnail URL is not an official HTTPS ytimg host")
        return table.get(url)

    return fetch


def test_visual_profile_separa_clara_de_escura():
    clara = visual_profile(_plain((235, 235, 235)))
    escura = visual_profile(_plain((25, 25, 25)))
    assert clara["brilho"] > escura["brilho"] + 150
    assert set(clara) >= {
        "brilho",
        "contraste",
        "saturacao",
        "quentes",
        "cores_dominantes",
        "peso_texto_topo",
        "peso_texto_base",
        "assimetria_direita_esquerda",
    }


def test_visual_profile_texto_grande_no_topo_aumenta_peso_do_topo():
    com = visual_profile(_text_top())
    sem = visual_profile(_no_text())
    assert com["peso_texto_topo"] > sem["peso_texto_topo"]
    assert com["peso_texto_topo"] > com["peso_texto_base"]
    assert com["contraste"] > sem["contraste"]


def test_visual_profile_cores_quentes_e_dominantes():
    quente = visual_profile(_plain((230, 90, 20)))
    fria = visual_profile(_plain((20, 90, 230)))
    assert quente["quentes"] > 90
    assert fria["quentes"] < 5
    assert 1 <= len(quente["cores_dominantes"]) <= 3
    assert all(re.fullmatch(r"#[0-9a-f]{6}", cor) for cor in quente["cores_dominantes"])


def test_study_grava_arquivo_e_conta_sem_imagem(tmp_path: Path):
    table = {}
    outliers = []
    for i in range(6):
        url = f"https://i.ytimg.com/vi/o{i}/hqdefault.jpg"
        table[url] = _text_top((200, 60, 30)) if i % 2 else _no_text((240, 240, 240))
        outliers.append(_outlier(url, i))
    outliers.append({"titulo": "sem url", "canal": "c"})
    outliers.append(_outlier("https://i.ytimg.com/vi/falta/hqdefault.jpg", 99))
    outliers.append(_outlier("https://evil.example.com/x.jpg", 98))
    others = [_outlier(f"https://i.ytimg.com/vi/x{i}/hqdefault.jpg", i) for i in range(3)]
    for item in others:
        table[item["url"]] = _no_text((30, 30, 30))

    data = study_thumbnails(
        tmp_path,
        outliers=outliers,
        others=others,
        fetch=_fake_fetch(table),
        today=TODAY,
    )

    arquivo = tmp_path / "market" / "thumbs-2026-12-11.json"
    assert arquivo.is_file()
    gravado = json.loads(arquivo.read_text(encoding="utf-8"))
    assert gravado["status"] == "OK"
    assert data["n"] == {"outliers": 6, "outros": 3}
    assert data["sem_imagem"]["outliers"] == 3
    assert data["sem_imagem"]["outros"] == 0
    assert data["diferencas"]["peso_texto_topo"]["absoluta"] > 0
    assert gravado["medias"]["outliers"]["brilho"] != gravado["medias"]["outros"]["brilho"]


def test_study_respeita_limite_de_20(tmp_path: Path):
    png = _no_text((120, 120, 120))
    outliers = [_outlier(f"https://i.ytimg.com/vi/o{i}/a.jpg", i) for i in range(25)]
    others = [_outlier(f"https://i.ytimg.com/vi/x{i}/a.jpg", i) for i in range(25)]
    table = {item["url"]: png for item in outliers + others}

    data = study_thumbnails(
        tmp_path, outliers=outliers, others=others, fetch=_fake_fetch(table), today=TODAY
    )

    assert data["n"] == {"outliers": 20, "outros": 20}
    assert data["limite_amostra"] == 20


def test_study_amostra_pequena_sem_conclusoes(tmp_path: Path):
    png = _no_text((120, 120, 120))
    outliers = [_outlier(f"https://i.ytimg.com/vi/o{i}/a.jpg", i) for i in range(4)]
    others = [_outlier(f"https://i.ytimg.com/vi/x{i}/a.jpg", i) for i in range(4)]
    table = {item["url"]: png for item in outliers + others}

    data = study_thumbnails(
        tmp_path, outliers=outliers, others=others, fetch=_fake_fetch(table), today=TODAY
    )

    assert data["status"] == "AMOSTRA_PEQUENA"
    assert data["diferencas"] is None
    assert (tmp_path / "market" / "thumbs-2026-12-11.json").is_file()


def test_study_juiz_chamado_e_erro_ignorado(tmp_path: Path):
    png = _no_text((120, 120, 120))
    outliers = [_outlier(f"https://i.ytimg.com/vi/o{i}/a.jpg", i) for i in range(5)]
    others = [_outlier(f"https://i.ytimg.com/vi/x{i}/a.jpg", i) for i in range(3)]
    table = {item["url"]: png for item in outliers + others}
    chamadas: list[bytes] = []

    def juiz_ok(imagem: bytes) -> dict:
        chamadas.append(imagem)
        return {"nota": "letreiro claro"}

    data = study_thumbnails(
        tmp_path,
        outliers=outliers,
        others=others,
        fetch=_fake_fetch(table),
        today=TODAY,
        judge=juiz_ok,
    )
    assert len(chamadas) == 5
    assert data["itens"]["outliers"][0]["juiz"] == {"nota": "letreiro claro"}
    assert "juiz" not in data["itens"]["outros"][0]

    def juiz_quebra(_imagem: bytes) -> dict:
        raise RuntimeError("modelo fora")

    data2 = study_thumbnails(
        tmp_path / "b",
        outliers=outliers,
        others=others,
        fetch=_fake_fetch(table),
        today=TODAY,
        judge=juiz_quebra,
    )
    assert data2["status"] == "OK"
    assert "juiz" not in data2["itens"]["outliers"][0]


def _grava_estudo(storage: Path, dia: str, diferencas: dict | None, status: str = "OK") -> None:
    write_json_atomic(
        storage / "market" / f"thumbs-{dia}.json",
        {"data": dia, "status": status, "diferencas": diferencas},
    )


def test_hints_gera_frase_com_diferenca_grande(tmp_path: Path):
    _grava_estudo(
        tmp_path,
        "2026-12-11",
        {
            "brilho": {"absoluta": 30.0, "relativa": 0.2},
            "contraste": {"absoluta": 1.0, "relativa": 0.02},
            "quentes": {"absoluta": 3.0, "relativa": 0.1},
            "peso_texto_topo": {"absoluta": 0.05, "relativa": 0.4},
        },
    )

    texto = thumb_hints(tmp_path)

    assert "letreiro grande no topo" in texto
    assert "claras" in texto
    assert "cores quentes" not in texto
    frases = [f for f in texto.split(". ") if f.strip()]
    assert 1 <= len(frases) <= 4


def test_hints_vazio_sem_diferenca_grande_ou_sem_dados(tmp_path: Path):
    assert thumb_hints(tmp_path) == ""
    _grava_estudo(
        tmp_path,
        "2026-12-11",
        {"brilho": {"absoluta": 2.0, "relativa": 0.03}},
    )
    assert thumb_hints(tmp_path) == ""
    _grava_estudo(tmp_path, "2026-12-10", None, status="AMOSTRA_PEQUENA")
    assert thumb_hints(tmp_path) == ""


def test_hints_nunca_cita_nvg_ou_oculos(tmp_path: Path):
    _grava_estudo(
        tmp_path,
        "2026-12-11",
        {
            "brilho": {"absoluta": 30.0, "relativa": -0.3},
            "contraste": {"absoluta": 9.0, "relativa": 0.5},
            "quentes": {"absoluta": 15.0, "relativa": 0.9},
            "peso_texto_topo": {"absoluta": 0.1, "relativa": 0.8},
        },
    )

    texto = thumb_hints(tmp_path)

    assert texto
    assert not re.search(r"nvg|óculos|oculos|gpnvg", texto, re.IGNORECASE)


def test_hints_ignora_arquivo_corrompido(tmp_path: Path):
    pasta = tmp_path / "market"
    pasta.mkdir()
    (pasta / "thumbs-2026-12-11.json").write_text("{não é json", encoding="utf-8")
    assert thumb_hints(tmp_path) == ""
