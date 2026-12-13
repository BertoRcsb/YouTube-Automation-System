from __future__ import annotations

import asyncio
from typing import Any

import pytest

from src.application.services.natural_text import (
    HUMAN_BANK,
    KINDS,
    check_natural,
    reel_caption,
    short_variants,
)

RUINS_CAPA = [
    ("Explosão no saco de areia", ["parece rótulo de evento"]),
    ("Tiro no muro", ["parece rótulo de evento"]),
    ("Combate observado no jogo", ["parece rótulo de evento ('observado no jogo')"]),
    ("Explosão perto do posto", ["parece rótulo de evento"]),
]

BONS_TITULO = [
    "Essa explosão estourou do meu lado!",
    "Granada resolve?",
    "Inimigo atravessando a rua a 100 metros… e tinha mais.",
    "Foi por pouco.",
]


class FakeLLM:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    async def generate(self, prompt: str, *, metadata: dict[str, Any] | None = None) -> dict:
        self.calls.append((prompt, metadata))
        if self.error is not None:
            raise self.error
        return self.response


MOMENT = {
    "event": "EXPLOSION",
    "descricao": "explosão perto de um muro de sacos",
    "transcricao": "",
    "cenario": "Arma Reforger, base",
}


@pytest.mark.parametrize(("texto", "esperado"), RUINS_CAPA)
def test_ruins_recusados_com_motivo_exato(texto: str, esperado: list[str]) -> None:
    assert check_natural(texto, "capa") == esperado


@pytest.mark.parametrize("texto", BONS_TITULO)
def test_bons_passam(texto: str) -> None:
    assert check_natural(texto, "titulo_short") == []


def test_primeira_pessoa_ou_pergunta_libera_forma_de_rotulo() -> None:
    assert check_natural("Explosão no meu quintal", "titulo_short") == []
    assert check_natural("Tiro no muro?", "titulo_short") == []


def test_observado_no_jogo_em_qualquer_caixa() -> None:
    problemas = check_natural("Morte observada no jogo", "titulo_short")
    assert problemas == ["parece rótulo de evento ('observado no jogo')"]


def test_repete_abertura_recente() -> None:
    problemas = check_natural("Foi por pouco.", "capa", recent=["Foi por pouco, quase não deu."])
    assert problemas == ["repete a abertura de uma publicação recente"]


def test_repete_palavra_evento_das_3_recentes() -> None:
    problemas = check_natural(
        "Essa explosão ficou perto!", "titulo_short", recent=["Explosão do outro lado!"]
    )
    assert problemas == ["repete a palavra-evento de uma publicação recente"]


def test_abertura_olha_so_as_8_mais_recentes() -> None:
    recent = [f"Assunto número {i}" for i in range(8)] + ["Foi por pouco, sério."]
    assert check_natural("Foi por pouco.", "capa", recent=recent) == []
    recent_com_match_no_8 = [f"Assunto número {i}" for i in range(7)] + [
        "Foi por pouco, sério.",
        "Outro assunto",
    ]
    assert check_natural("Foi por pouco.", "capa", recent=recent_com_match_no_8) == [
        "repete a abertura de uma publicação recente"
    ]


def test_palavra_evento_olha_so_as_3_mais_recentes() -> None:
    recent = ["Oi tudo bem", "Oi de novo", "Oi mais uma", "Tiro no muro"]
    assert check_natural("Essa rajada passou raspando!", "titulo_short", recent=recent) == []


def test_capa_limites() -> None:
    assert check_natural("uma duas três quatro cinco seis sete", "capa") == [
        "capa com mais de 6 palavras"
    ]
    assert check_natural("Foi por pouco 😅", "capa") == ["capa com emoji"]
    assert check_natural("Foi por pouco #fps", "capa") == ["capa com hashtag"]
    assert check_natural("Foi por pouco..", "capa") == ["ponto final duplo"]


def test_emoji_maximo_um() -> None:
    assert check_natural("Foi por pouco 😅😅", "legenda_reel") == ["emoji demais (máximo 1)"]
    assert check_natural("Foi por pouco 😅", "legenda_reel") == []


def test_titulo_limites() -> None:
    assert check_natural("a" * 101, "titulo_short") == [
        "título com mais de 100 caracteres (sem hashtags)"
    ]
    quinze = " ".join(["oi"] * 15)
    assert check_natural(quinze, "titulo_short") == ["título com mais de 14 palavras"]
    assert check_natural("FOI POR POUCO", "titulo_short") == ["título todo em maiúsculas"]


def test_legenda_limites() -> None:
    assert check_natural("x" * 2201, "legenda_reel") == ["legenda com mais de 2.200 caracteres"]
    seis = "Foi por pouco " + " ".join(f"#tag{i}" for i in range(6))
    assert check_natural(seis, "legenda_reel") == ["legenda com mais de 5 hashtags"]


def test_tipo_desconhecido_levanta() -> None:
    with pytest.raises(ValueError):
        check_natural("Foi por pouco.", "thumb")


def test_banco_humano_passa_em_todos_os_tipos() -> None:
    assert set(HUMAN_BANK) == {"COMBAT", "EXPLOSION", "RESCUE", "ADVANCE", "DEATH", "HUMOR"}
    for frases in HUMAN_BANK.values():
        assert len(frases) == 5
        for frase in frases:
            for kind in KINDS:
                assert check_natural(frase, kind) == [], (frase, kind)


def test_short_variants_escolhe_pergunta_entre_as_que_passam() -> None:
    llm = FakeLLM(
        response={
            "text": "",
            "json": {
                "variantes": [
                    "Tiro no muro",
                    "Essa rajada passou raspando!",
                    "Granada resolve?",
                    "Foi por pouco.",
                ]
            },
        }
    )
    resultado = asyncio.run(
        short_variants(llm, moment=MOMENT, game="Arma Reforger", avoid=[], kind="capa")
    )
    assert resultado == {
        "escolhido": "Granada resolve?",
        "alternativas": ["Essa rajada passou raspando!", "Foi por pouco."],
        "fonte": "llm",
        "descartadas": [{"texto": "Tiro no muro", "motivos": ["parece rótulo de evento"]}],
    }
    prompt, metadata = llm.calls[0]
    assert "Arma Reforger" in prompt
    assert "EXPLOSION" in prompt
    assert metadata is not None and "json_schema" in metadata


def test_short_variants_sem_llm_usa_banco_do_evento() -> None:
    resultado = asyncio.run(short_variants(None, moment=MOMENT, game=None, avoid=[], kind="capa"))
    assert resultado["fonte"] == "banco"
    assert resultado["escolhido"] in HUMAN_BANK["EXPLOSION"]
    assert len(resultado["alternativas"]) == 2
    assert resultado["descartadas"] == []


def test_short_variants_falha_do_provedor_cai_no_banco_sem_vazar_mensagem() -> None:
    llm = FakeLLM(error=RuntimeError("chave secreta xyz"))
    resultado = asyncio.run(short_variants(llm, moment=MOMENT, game=None, avoid=[], kind="capa"))
    assert resultado["fonte"] == "banco"
    assert resultado["descartadas"] == [
        {"texto": "", "motivos": ["falha do provedor: RuntimeError"]}
    ]
    assert "xyz" not in str(resultado)


def test_short_variants_tudo_reprovado_cai_no_banco() -> None:
    llm = FakeLLM(response={"text": "", "json": {"variantes": ["Tiro no muro", "Morte no rio"]}})
    resultado = asyncio.run(short_variants(llm, moment=MOMENT, game=None, avoid=[], kind="capa"))
    assert resultado["fonte"] == "banco"
    assert len(resultado["descartadas"]) == 2


def test_short_variants_le_json_do_texto_quando_json_vazio() -> None:
    llm = FakeLLM(response={"text": '{"variantes": ["Granada resolve?"]}', "json": None})
    resultado = asyncio.run(short_variants(llm, moment=MOMENT, game=None, avoid=[], kind="capa"))
    assert resultado["escolhido"] == "Granada resolve?"
    assert resultado["fonte"] == "llm"


def test_reel_caption_usa_legenda_reel() -> None:
    llm = FakeLLM(response={"text": "", "json": {"variantes": ["Foi por pouco."]}})
    resultado = asyncio.run(reel_caption(llm, moment=MOMENT, game=None, avoid=[]))
    assert resultado["escolhido"] == "Foi por pouco."
    _, metadata = llm.calls[0]
    assert metadata is not None
    assert "legenda" in llm.calls[0][0]


def test_is_detector_text_pega_texto_do_detector_e_rotulos() -> None:
    from src.application.services.natural_text import is_detector_text

    assert is_detector_text(
        "High visual activity frame from local asset (contrast=79.2, sharpness=5792.8)"
    )
    assert is_detector_text("Explosão observada no jogo")
    assert is_detector_text("Deslocamento sem combate")
    assert is_detector_text("Corte: aguardando revisão editorial")
    assert not is_detector_text("Inimigo atravessando a rua a 100 metros… e tinha mais.")


def test_check_natural_recusa_texto_do_detector() -> None:
    texto = "High visual activity frame from local asset (contrast=79.2, sharpness=5792.8)"
    assert check_natural(texto, "titulo_longo") == ["texto técnico do detector"]
    assert check_natural("Deslocamento sem combate", "titulo_short") == [
        "texto técnico do detector"
    ]


def test_titulo_longo_recusa_duracao_em_minutos() -> None:
    from src.application.services.natural_text import check_natural as checar

    problemas = checar("Combate de 24 min no Texas", "titulo_longo")
    assert any("minutos" in p for p in problemas)
    assert checar("Defendi o Brasil contra uma invasão na Amazônia", "titulo_longo") == []


def test_titulo_longo_limite_de_100_caracteres_e_hashtag() -> None:
    from src.application.services.natural_text import check_natural as checar

    assert checar("a" * 101, "titulo_longo") == [
        "título de vídeo longo com mais de 100 caracteres"
    ]
    assert checar("a" * 100, "titulo_longo") == []
    assert checar("Defendi o Brasil #fps", "titulo_longo") == ["título com hashtag"]
    assert checar("FOI POR POUCO NA AMAZÔNIA", "titulo_longo") == [
        "título todo em maiúsculas"
    ]
    assert checar("Defendi o Brasil 😅", "titulo_longo") == ["título com emoji"]


def test_titulo_longo_no_banco_e_kind_registrado() -> None:
    from src.application.services.natural_text import KINDS

    assert "titulo_longo" in KINDS
    for frases in HUMAN_BANK.values():
        for frase in frases:
            assert check_natural(frase, "titulo_longo") == [], frase


def test_short_variants_titulo_longo_prefere_ate_70_caracteres() -> None:
    longa = "Ataque gigante na Amazônia brasileira contra a base inteira, sem nenhuma ajuda de ninguém"
    curta = "Defendi o Brasil contra uma invasão na Amazônia"
    llm = FakeLLM(response={"text": "", "json": {"variantes": [longa, curta]}})
    resultado = asyncio.run(
        short_variants(llm, moment=MOMENT, game=None, avoid=[], kind="titulo_longo")
    )
    assert resultado["escolhido"] == curta
    assert resultado["fonte"] == "llm"
    prompt, _ = llm.calls[0]
    assert "papel + risco + lugar" in prompt
