"""Funções puras do estudo de canais para Shorts (spec 018, T26b). Sem rede, sem imagens."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def estudo():
    spec = importlib.util.spec_from_file_location(
        "estudo_canais", ROOT / "scripts" / "estudo_canais.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("155mm VS MI8", {"x_vs_y", "conceito_curto"}),
        ("The most embarrassing thing you can do in Arma Reforger", {"superlativo"}),
        ("Granada resolve?", {"pergunta"}),
        ("Explosão no saco de areia", {"rotulo_de_evento", "conceito_curto"}),
        ("Eu corri e a base caiu", {"primeira_pessoa"}),
        ("5 erros que todo iniciante comete", {"numero"}),
    ],
)
def test_classify_short_title_exemplos_reais(estudo, title, expected):
    assert set(estudo.classify_short_title(title)) == expected


def test_classify_short_title_ordem_fixa(estudo):
    labels = estudo.classify_short_title("155mm VS MI8")
    assert labels == ["x_vs_y", "conceito_curto"]


def test_numero_ignora_digito_colado_em_palavra(estudo):
    # "155mm" e "MI8" não são números soltos
    assert "numero" not in estudo.classify_short_title("155mm VS MI8")


def test_vazio_nao_classifica(estudo):
    assert estudo.classify_short_title("") == []
    assert estudo.classify_short_title("   ") == []


def test_top_short_titles_por_grupo_e_limite(estudo):
    def video(group, fmt, ratio, title):
        return {
            "grupo": group,
            "format": fmt,
            "ratio": ratio,
            "views": int((ratio or 0) * 100),
            "channel_title": "Canal",
            "title": title,
        }

    videos = [video("arma_int", "short", float(i), f"Título {i} vs x") for i in range(1, 11)]
    videos.append(video("arma_int", "long", 99.0, "Longo não entra"))
    videos.append(video("gt7_int", "short", None, "Sem amostra não entra"))
    videos.append(video("gt7_br", "short", 3.0, "Eu fiz isso"))

    result = estudo.top_short_titles(videos)

    assert list(result) == ["arma_int", "gt7_br"]
    assert len(result["arma_int"]) == 8
    assert result["arma_int"][0]["ratio"] == 10.0
    assert "x_vs_y" in result["arma_int"][0]["rotulos"]
    assert "primeira_pessoa" in result["gt7_br"][0]["rotulos"]
