"""Gera a thumbnail épica da live de 18/11 a partir da capa de referência lC6RKumW73c.

Uso:
  ALLOW_INSECURE_KEYRING=1 PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring \
    python3 scripts/generate_epic_thumbnail_live_2026_11_18.py --variant A [--provider gemini|openai]

Escreve storage/live_sessions/live-2026-11-18/thumbnail-epica-<variant>.jpg (1280x720) e
o PNG bruto ao lado. Zero escrita no YouTube.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import sys
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

SESSION_DIR = ROOT / "storage/live_sessions/live-2026-11-18"
REFERENCE = ROOT / "storage/working/thumbnail_reference_lC6RKumW73c/thumbnail-original.jpg"
APPROVED_OPERATOR = SESSION_DIR / "thumbnail.jpg"

VARIANTS = {
    "A": {
        "line1": "GUERRA",
        "line2": "REAL?",
        "line3": "AO VIVO NO J4CKASS",
    },
    "B": {
        "line1": "UMA GUERRA",
        "line2": "DE VERDADE?",
        "line3": "AO VIVO NO J4CKASS",
    },
}


def build_prompt(v: dict[str, str]) -> str:
    return f"""Crie uma thumbnail de YouTube 16:9 (1280x720) para uma live de Arma Reforger no PS5, no mesmo estilo visual da PRIMEIRA imagem de referência (mesma linguagem gráfica, mesma tipografia, mesma paleta, mesma posição dos logos), mas com uma cena NOVA e MAIS ÉPICA.

CENA (gere do zero, não copie a cena da referência):
- Operador brasileiro em primeiro plano, à direita, ocupando cerca de 45% da largura, de corpo três quartos, avançando em direção à câmera com fuzil erguido, gritando uma ordem no rádio do headset. Rosto parcialmente visível, expressão intensa, pintura facial, capacete tático com suporte de visão noturna de quatro tubos (NVG quad) levantado, headset, balaclava, colete porta-placas, patch da bandeira do Brasil no ombro.
- Fundo: base militar em chamas ao entardecer sob céu tempestuoso azul-escuro, torre de vigia, caminhão militar, floresta de pinheiros. Helicóptero militar passando baixo com holofote aceso, tracers alaranjados cruzando o céu, explosão com bola de fogo ao fundo, fumaça densa, chuva fina e faíscas.
- Iluminação: contraste forte entre laranja-fogo (lado da explosão) e azul frio (lado da tempestade) no rosto e no equipamento do operador, como na referência.
- Estilo: fotorrealista cinematográfico, nitidez alta, cores saturadas, contraste alto, dramático, sem desfoque no operador.

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem outros textos):
- Linha 1, canto superior esquerdo, fonte brush/pincelada grossa, BRANCA com contorno preto e sombra: "{v["line1"]}"
- Linha 2, logo abaixo, mesma fonte brush, maior, com gradiente AMARELO para LARANJA e uma mancha/respingo VERMELHO atrás: "{v["line2"]}"
- Linha 3, abaixo, menor, fonte condensada bold, AMARELA com contorno preto: "{v["line3"]}"
- As três linhas ficam na metade esquerda, empilhadas, sem cobrir o operador.

LOGOS (idênticos aos da referência, sem deformar):
- Logo da PlayStation seguido de "PS5" em branco, à esquerda, abaixo do texto.
- Wordmark "ARMA REFORGER" oficial em branco, à esquerda, abaixo do PS5, com "ARMA" grande e "REFORGER" menor embaixo, com as asas estilizadas.

NÃO inclua: o texto "O PULSO VOLTOU" nem "SALVEI MEU AMIGO", marca d'água, bordas, legendas extras, sangue em destaque, interface de jogo, outros logos."""


def build_prompt_standalone(v: dict[str, str]) -> str:
    """Prompt sem referência de imagem (OpenAI ignora reference_images)."""
    return f"""Thumbnail de YouTube 16:9 para uma live de Arma Reforger no PS5, estilo "gamer" de alto impacto, fotorrealista cinematográfico, cores saturadas, contraste alto.

CENA:
- Operador brasileiro em primeiro plano, à direita, ocupando cerca de 45% da largura, corpo em três quartos, avançando em direção à câmera com fuzil erguido e gritando uma ordem no rádio do headset. Rosto parcialmente visível, expressão intensa, pintura facial, capacete tático em camuflagem com suporte de visão noturna de quatro tubos (NVG quad) levantado, headset tático, balaclava, colete porta-placas, patch da bandeira do Brasil no ombro.
- Fundo: base militar em chamas ao entardecer sob céu tempestuoso azul-escuro, torre de vigia, caminhão militar, floresta de pinheiros. Helicóptero militar passando baixo com holofote aceso, tracers alaranjados cruzando o céu, explosão com bola de fogo ao fundo, fumaça densa, chuva fina e faíscas.
- Iluminação: contraste forte entre laranja-fogo (lado da explosão) e azul frio (lado da tempestade) no rosto e no equipamento do operador. Operador nítido, fundo com leve profundidade.

TEXTO (renderize EXATAMENTE estas palavras, em maiúsculas, sem nenhum outro texto):
- Linha 1, canto superior esquerdo, fonte brush/pincelada grossa estilo grafite, BRANCA com contorno preto e sombra projetada: "{v["line1"]}"
- Linha 2, logo abaixo, mesma fonte brush, MAIOR, preenchida com gradiente AMARELO para LARANJA, com uma mancha/respingo de tinta VERMELHA atrás das letras: "{v["line2"]}"
- Linha 3, abaixo, menor, fonte condensada bold, AMARELA com contorno preto: "{v["line3"]}"
- As três linhas ficam na metade esquerda, empilhadas, sem cobrir o operador.

LOGOS (nítidos, sem deformar, à esquerda, abaixo do texto):
- Símbolo da PlayStation seguido da palavra "PS5" em branco.
- Abaixo, o wordmark "ARMA REFORGER": "ARMA" em letras grandes brancas, bold, com asas estilizadas nas laterais, e "REFORGER" menor em branco logo abaixo.

NÃO inclua: marca d'água, bordas, legendas extras, interface de jogo, outros logos, texto além do especificado."""


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=sorted(VARIANTS), default="A")
    parser.add_argument("--provider", choices=["gemini", "openai"], default="gemini")
    parser.add_argument("--model", default=None)
    parser.add_argument("--n", type=int, default=1)
    args = parser.parse_args()

    from src.infrastructure.secrets.keyring_provider import KeyringSecretProvider

    secrets = KeyringSecretProvider()
    if args.provider == "gemini":
        from src.infrastructure.ai.gemini_providers import GeminiImageProvider

        provider = GeminiImageProvider(secrets, model=args.model)
    else:
        from src.infrastructure.ai.openai_providers import OpenAIImageProvider

        provider = OpenAIImageProvider(secrets, model=args.model)

    if not await provider.is_available():
        print(f"provider {args.provider} indisponível (sem chave ou sem SDK)")
        return 2

    if provider.name == "openai":
        prompt = build_prompt_standalone(VARIANTS[args.variant])
        refs: list[bytes] = []
    else:
        prompt = build_prompt(VARIANTS[args.variant])
        refs = [REFERENCE.read_bytes()]
        if APPROVED_OPERATOR.exists():
            refs.append(APPROVED_OPERATOR.read_bytes())
            prompt += (
                "\n\nA SEGUNDA imagem de referência mostra o operador aprovado pelo canal "
                "(capacete, NVG, headset, bandeira do Brasil): mantenha a identidade desse "
                "operador, mas em pose de ação, não a pose estática."
            )

    print(f"provider={provider.name} model={provider.model} variant={args.variant} refs={len(refs)}")
    images = await provider.generate(prompt, aspect_ratio="16:9", reference_images=refs, n=args.n)
    if not images:
        print("nenhuma imagem retornada")
        return 3

    (SESSION_DIR / "prompts").mkdir(exist_ok=True)
    (SESSION_DIR / "prompts" / f"thumbnail-epica-{args.variant}.{provider.name}.txt").write_text(prompt)

    for idx, img in enumerate(images):
        suffix = "" if len(images) == 1 else f"-{idx + 1}"
        raw_path = SESSION_DIR / f"thumbnail-epica-{args.variant}{suffix}.{provider.name}.png"
        raw_path.write_bytes(img.image_bytes)

        im = Image.open(io.BytesIO(img.image_bytes)).convert("RGB")
        w, h = im.size
        target = 16 / 9
        if w / h > target:
            new_w = int(h * target)
            left = (w - new_w) // 2
            im = im.crop((left, 0, left + new_w, h))
        elif w / h < target:
            new_h = int(w / target)
            top = (h - new_h) // 2
            im = im.crop((0, top, w, top + new_h))
        im = im.resize((1280, 720), Image.LANCZOS)

        jpg_path = SESSION_DIR / f"thumbnail-epica-{args.variant}{suffix}.jpg"
        im.save(jpg_path, "JPEG", quality=92, optimize=True)
        data = jpg_path.read_bytes()
        print(
            f"ok raw={raw_path.name} ({w}x{h}) -> {jpg_path.name} "
            f"bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
