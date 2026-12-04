"""Epic live-cover prompt of the day (spec 004).

Quality mould taken from the covers the owner approved (brush headline, fire vs
cold-blue rim light, PS5 + ARMA REFORGER logos, server strip). Scene, mood and
headline change every day: a text LLM writes them; a fixed bank is the fallback.
The AI draws scene, text and logos; the owner checks letters and logos at review.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

MOODS: dict[str, str] = {
    "heroico": "heroico: contra-plongée, luz dourada de fogo no rosto, postura de quem não recua",
    "dark_triunfante": "dark triunfante: silhueta imponente sobre cenário devastado, fumaça escura, brasas e contraluz",
    "combate": "combate: ação no auge, tracers cruzando o céu, explosão ao fundo, poeira e faíscas no ar",
    "virada_de_vida": "virada de vida: um ponto sem volta, rosto tenso e decidido, tudo em jogo, luz fria contra fogo",
}

# Scenery of the day. The operator and style blocks are fixed, only the scene changes.
SCENE_BANK: tuple[tuple[str, str], ...] = (
    ("combate", "base militar em chamas ao entardecer, torre de vigia, caminhão militar, helicóptero baixo com holofote e explosão ao fundo"),
    ("heroico", "colina de pinheiros ao amanhecer, fogo distante no vale, esquadrão se aproximando atrás do operador sob céu de tempestade"),
    ("dark_triunfante", "vila destruída sob céu vermelho, fumaça subindo dos telhados, operador em pé sobre os escombros com a bandeira do Brasil no ombro"),
    ("virada_de_vida", "ponte no meio da névoa fria, luzes de explosão no horizonte, operador parado olhando para a câmera antes de atravessar"),
    ("combate", "rua de cidade em combate urbano, carro blindado em chamas, tracers alaranjados nos prédios e chuva fina refletindo o fogo"),
    ("heroico", "pista de aeródromo ao pôr do sol, helicóptero decolando atrás, operador avançando com o fuzil erguido e poeira dourada"),
    ("dark_triunfante", "floresta queimada à noite, brasas voando, silhueta do operador com NVG levantado contra uma parede de fogo"),
    ("virada_de_vida", "porta de bunker iluminada por faíscas, operador de costas para o fogo e de frente para a escuridão, rádio na mão"),
    ("combate", "campo aberto sob tempestade, explosão de artilharia ao longe, operador correndo em direção à câmera com a equipe atrás"),
    ("heroico", "ponto de extração em montanha, fumaça colorida, helicóptero chegando e operador estendendo a mão para a câmera"),
)

# (line1, line2, line3): hook, question or encouragement. Never claims an unconfirmed result.
HEADLINE_BANK: tuple[tuple[str, str, str], ...] = (
    ("GUERRA", "REAL?", "AO VIVO NO J4CKASS"),
    ("VAI DAR", "PRA SEGURAR?", "ESQUADRÃO EM AÇÃO"),
    ("NINGUÉM", "RECUA!", "VEM COMIGO AO VIVO"),
    ("UMA VIDA", "SÓ", "SOBREVIVE QUEM AGUENTA"),
    ("HORA DA", "OPERAÇÃO", "ENTRA NA LIVE"),
    ("SERÁ QUE", "VOLTAMOS?", "COMBATE AO VIVO"),
    ("O PLANO", "VAI FUNCIONAR?", "VOCÊ DECIDE NO CHAT"),
    ("SEM", "VOLTA", "TUDO EM JOGO AO VIVO"),
    ("FOGO", "CRUZADO!", "VEM PRO COMBATE"),
    ("QUEM", "AGUENTA?", "MILSIM AO VIVO"),
)

_FORBIDDEN = ("VENCEMOS", "VITORIA", "VITÓRIA", "GANHAMOS", "MORREU", "MORREMOS", "DERROTA", "PERDEMOS", "GANHOU")
_LIMITS = {"linha1": 3, "linha2": 3, "linha3": 5}
_MAX_CHARS = 28
_REQUIRED = ("cena", "clima", "linha1", "linha2", "linha3")


class EpicCopyError(ValueError):
    """The scene/headline of the day failed validation."""


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


def headline_key(copy: dict) -> str:
    return _fold(f"{copy.get('linha1', '')} {copy.get('linha2', '')}").strip()


def validate_copy(raw: Any) -> dict[str, str]:
    """Normalize the day's copy (uppercase lines) or raise ``EpicCopyError``."""
    if not isinstance(raw, dict):
        raise EpicCopyError("copy is not an object")
    copy: dict[str, str] = {}
    for field in _REQUIRED:
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise EpicCopyError(f"missing field {field}")
        copy[field] = re.sub(r"\s+", " ", value.strip())
    if copy["clima"] not in MOODS:
        raise EpicCopyError(f"unknown mood {copy['clima']}")
    for field, max_words in _LIMITS.items():
        copy[field] = copy[field].upper()
        if len(copy[field].split()) > max_words or len(copy[field]) > _MAX_CHARS:
            raise EpicCopyError(f"{field} too long")
        if any(word in copy[field] for word in _FORBIDDEN):
            raise EpicCopyError(f"{field} claims an unconfirmed result")
    if len(copy["cena"]) < 30:
        raise EpicCopyError("scene too short")
    return copy


def pick_fallback(seed_key: str, avoid: Sequence[dict] = ()) -> dict[str, str]:
    """Deterministic scene + headline from the bank, avoiding recent ones."""
    used_scenes = {_fold(str(row.get("cena", ""))) for row in avoid}
    used_headlines = {headline_key(row) for row in avoid}
    digest = int(hashlib.sha256(seed_key.encode()).hexdigest(), 16)
    combos = len(SCENE_BANK) * len(HEADLINE_BANK)
    choice: dict[str, str] = {}
    for bump in range(combos):
        n = digest + bump * 7919
        mood, scene = SCENE_BANK[n % len(SCENE_BANK)]
        n //= len(SCENE_BANK)
        line1, line2, line3 = HEADLINE_BANK[n % len(HEADLINE_BANK)]
        choice = {"cena": scene, "clima": mood, "linha1": line1, "linha2": line2, "linha3": line3}
        if _fold(scene) not in used_scenes and headline_key(choice) not in used_headlines:
            return choice
    return choice


_STYLE = """Estilo: fotorrealista cinematográfico, nitidez alta, cores saturadas, contraste alto, dramático, operador nítido, fundo com leve profundidade.
Iluminação: contraste forte entre laranja-fogo (lado da explosão) e azul frio (lado da tempestade) no rosto e no equipamento do operador."""

_OPERATOR = (
    "Operador brasileiro em primeiro plano, à direita, ocupando cerca de 45% da largura, corpo em três quartos, "
    "olhar intenso, pintura facial, capacete tático em camuflagem com suporte de visão noturna de quatro tubos (NVG quad) "
    "levantado, headset tático, balaclava, colete porta-placas e patch da bandeira do Brasil no ombro."
)


def build_epic_prompt(
    copy: dict[str, str],
    context: dict | None = None,
    *,
    with_reference: bool = False,
    footer: str = "J4CKASS E BERTORCSB",
) -> str:
    """Full Portuguese prompt; ``with_reference`` adds the lines about reference images."""
    context = context or {}
    mood = MOODS[copy["clima"]]
    place = f"\n- Ambiente inspirado no mapa {context['map']}." if context.get("map") else ""
    reference = (
        "\nNo mesmo estilo visual das imagens de referência (linguagem gráfica, tipografia e posição dos logos), "
        "mas com uma cena NOVA, sem copiar a cena delas. Mantenha a identidade do operador aprovado."
        if with_reference
        else ""
    )
    return f"""Crie uma thumbnail de YouTube 16:9 (1280x720) para uma live de Arma Reforger no PS5, estilo "gamer" de alto impacto.{reference}

CENA (gere do zero):
- {_OPERATOR}
- Fundo: {copy["cena"]}.{place}
- Clima: {mood}.
- {_STYLE}

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem nenhum outro texto):
- Linha 1, canto superior esquerdo, fonte brush/pincelada grossa estilo grafite, BRANCA com contorno preto e sombra projetada: "{copy["linha1"]}"
- Linha 2, logo abaixo, mesma fonte brush, MAIOR, preenchida com gradiente AMARELO para LARANJA, com uma mancha/respingo de tinta VERMELHA atrás das letras: "{copy["linha2"]}"
- Linha 3, abaixo, menor, fonte condensada bold, AMARELA com contorno preto: "{copy["linha3"]}"
- As três linhas ficam na metade esquerda, empilhadas, sem cobrir o operador.

LOGOS (nítidos, sem deformar, à esquerda, abaixo do texto):
- Símbolo da PlayStation seguido da palavra "PS5" em branco.
- Abaixo, o wordmark "ARMA REFORGER": "ARMA" em letras grandes brancas, bold, com asas estilizadas nas laterais, e "REFORGER" menor em branco logo abaixo.

FAIXA: no canto inferior esquerdo, etiqueta amarela "SERVIDOR" e, ao lado, faixa preta com o texto branco "{footer}".

NÃO inclua: marca d'água, bordas, legendas extras, interface de jogo, outros logos, sangue em destaque, nem texto além do especificado."""


_SYSTEM = (
    "Você é diretor de arte de thumbnails de live de Arma Reforger (PS5, PT-BR). Responda SOMENTE com um objeto JSON "
    "com as chaves cena, clima, linha1, linha2, linha3, sem explicação."
)


def _instruction(context: dict, avoid: Sequence[dict]) -> str:
    moods = ", ".join(MOODS)
    recent = "; ".join(
        f"{row.get('linha1', '')} {row.get('linha2', '')} | cena: {str(row.get('cena', ''))[:60]}" for row in avoid[:5]
    )
    facts = {k: context.get(k) for k in ("map", "scenario", "campaign", "hook") if context.get(k)}
    return (
        "Escreva a cena e a headline da thumbnail de hoje.\n"
        f"Fatos confirmados da live (não invente outros): {json.dumps(facts, ensure_ascii=False) or '{}'}\n"
        f"Capas recentes a NÃO repetir (cena e headline): {recent or 'nenhuma'}\n"
        f"Clima: um de [{moods}]. Qualidade desejada: fotorrealista, épica, heroica ou dark triunfante, combate ou "
        "virada de vida, com curiosidade e encorajamento para quem vê.\n"
        "cena: uma frase descrevendo só o FUNDO (cenário, veículos, fogo, clima), sem o operador, sem texto.\n"
        "linha1 (até 3 palavras), linha2 (até 3 palavras, a mais forte), linha3 (até 5 palavras): em maiúsculas, em "
        "português do Brasil, gancho, pergunta ou convite. Nunca afirme vitória, morte ou resultado."
    )


def _parse_json(response: Any) -> Any:
    if not isinstance(response, dict):
        return None
    if isinstance(response.get("json"), dict):
        return response["json"]
    text = response.get("text")
    if not isinstance(text, str):
        return None
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


async def write_daily_copy(
    llm: Any,
    context: dict,
    avoid: Sequence[dict],
    *,
    seed_key: str,
) -> tuple[dict[str, str], str]:
    """Scene + headline of the day. Returns ``(copy, source)``; source is ``llm`` or ``bank``."""
    if llm is not None:
        try:
            response = await llm.generate(
                _instruction(context, avoid),
                metadata={"system": _SYSTEM, "max_tokens": 500, "temperature": 0.9},
            )
            copy = validate_copy(_parse_json(response))
            used = {headline_key(row) for row in avoid} | {_fold(str(row.get("cena", ""))) for row in avoid}
            if headline_key(copy) not in used and _fold(copy["cena"]) not in used:
                return copy, "llm"
        except Exception:  # LLM failure/invalid JSON never breaks the preparation
            pass
    return pick_fallback(seed_key, avoid), "bank"
