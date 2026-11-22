"""Apply the same vidIQ-maximised SEO treatment to the live replay 5eHz6PjGxaA.

Title chosen by measuring 15 variants with vidiq_score_title (type=long):
  current  "Arma Reforger PS5 ao vivo: avanco em varios pontos inimigos em Anizay"  81
  applied  "ACERTARAM DOIS E O COMBATE VIROU GUERRILHA! Arma Reforger PS5 Gameplay"  91
A higher-scoring variant (94) claimed "AINDA TOMAMOS A BASE", which the audio
does NOT support (the squad says "a esquerda e nossa", i.e. they hold a flank),
so it was rejected: score never outranks factual accuracy here.

Every claim is anchored in the real recording:
- "acertaram dois"      -> transcript 00:26:57 "Cara, acertou os dois, vei"
- "virou guerrilha"     -> transcript 02:08:22 "Esse aqui ta igual guerrilha, viu?"
                           and 02:10:19 "Eles estao misturados no meio da gente"
- chapters below        -> transcript timestamps + visually reviewed frames

vidIQ SEO factors targeted: primary keyword in title, in the first sentence of
the description and repeated naturally; secondary keywords from the PT-BR
keyword research (arma reforger gameplay = overall 65, arma reforger
multiplayer = competition 20); 22 tags at 453/500 by the real cost formula;
long description with chapters.

Preserves categoryId/defaultLanguage/defaultAudioLanguage; readback verifies.
"""
import asyncio
import json

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

VIDEO_ID = "5eHz6PjGxaA"

TITLE = "ACERTARAM DOIS E O COMBATE VIROU GUERRILHA! Arma Reforger PS5 Gameplay"

DESCRIPTION = """Live completa de Arma Reforger PS5 no servidor brasileiro J4CKASS MISSIONS [PVE][CROSSPLAY], mapa Anizay. Quase três horas de operação que começa em patrulha tranquila e termina em combate de guerrilha com inimigo misturado no meio da tropa.

O ponto de virada vem quando o inimigo acerta dois companheiros de uma vez: a prioridade deixa de ser avançar e passa a ser resgatar. RCP, adrenalina e a contagem pra ver se o cara volta — e volta. Depois disso a operação muda de cara: posição de sniper montada pra varrer o terreno, coordenadas passadas pelo rádio e, no fim, um combate de curta distância em que os inimigos entram no meio da gente e a esquerda só se segura na raça.

CAPÍTULOS
00:00 Patrulha inicial e preparação do esquadrão
16:44 Primeiro contato e inimigo eliminado
26:57 Acertaram dois da equipe de uma vez
28:54 Reanimação: RCP e adrenalina no companheiro caído
35:41 Posição de sniper e coordenadas pelo rádio
1:16:32 Inimigo avistado na mira entre as árvores
2:05:46 Onda de inimigos chegando na base
2:08:03 Segurando o flanco esquerdo
2:10:19 Virou guerrilha: inimigo misturado no meio da tropa

SOBRE O SERVIDOR
Arma Reforger multiplayer de verdade, sem mira automática e sem marcador de inimigo na tela. O J4CKASS roda Conflict PvE com inimigos modados, dificuldade bem acima do padrão e crossplay entre PlayStation, Xbox e PC. Cada erro de posicionamento custa a posição, e cada resgate conta.

Curte PVP? Vale testar nosso PVE hardcore também: dificuldade e intensidade na medida certa pra sentir adrenalina de verdade, sem abrir mão da emoção do PVP quando bater a vontade. Aqui a comunidade joga por diversão, seja PVE ou PVP — o que importa é se divertir junto.

Gameplay de Arma Reforger PS5 em português, direto do console. Lives todo dia às 21h e os melhores momentos saem em Shorts aqui no canal.

Comenta aí: você teria voltado pra reanimar o companheiro ou teria seguido o avanço?

#ArmaReforger #ArmaReforgerPS5 #MilSim #J4CKASS #Gameplay"""

TAGS = [
    "arma reforger", "arma reforger ps5", "arma reforger gameplay", "arma reforger multiplayer",
    "arma reforger brasil", "arma reforger pve", "arma reforger milsim", "arma reforger pvp",
    "arma reforger mods", "arma reforger ao vivo", "milsim brasil", "simulador militar",
    "servidor j4ckass", "anizay", "gameplay ps5", "jogos de guerra", "combate realista milsim",
    "fps tático", "arma reforger pt br", "gameplay tático", "melhores momentos arma reforger",
    "arma reforger crossplay",
]


def tag_cost(tags: list[str]) -> int:
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + len(tags) - 1


async def main() -> None:
    from googleapiclient.discovery import build

    assert len(TITLE) <= 100
    assert len(DESCRIPTION) <= 5000
    assert "<!--" not in DESCRIPTION
    cost = tag_cost(TAGS)
    assert cost <= 470, f"tag budget {cost} > 470"

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    youtube = build("youtube", "v3", credentials=credentials)

    current = youtube.videos().list(part="snippet", id=VIDEO_ID).execute()["items"][0]["snippet"]
    before = {
        "title": current.get("title"),
        "description_len": len(current.get("description", "")),
        "tag_count": len(current.get("tags") or []),
    }

    snippet = dict(current)
    snippet["title"] = TITLE
    snippet["description"] = DESCRIPTION
    snippet["tags"] = TAGS
    youtube.videos().update(part="snippet", body={"id": VIDEO_ID, "snippet": snippet}).execute()

    readback = youtube.videos().list(part="snippet,status", id=VIDEO_ID).execute()["items"][0]
    rb = readback["snippet"]
    verified = (
        rb["title"] == TITLE
        and rb["description"] == DESCRIPTION
        and sorted(rb.get("tags") or []) == sorted(TAGS)
        and rb.get("defaultAudioLanguage") == "pt-BR"
        and rb.get("categoryId") == "20"
    )
    result = {
        "video_id": VIDEO_ID,
        "before": before,
        "after": {
            "title": TITLE,
            "description_len": len(DESCRIPTION),
            "tag_count": len(TAGS),
            "tag_cost": cost,
            "vidiq_title_score": 91,
        },
        "privacy_status": readback["status"]["privacyStatus"],
        "verified": verified,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    out = "storage/working/live_optimizations/2026-11-14_live/replay_seo_optimization.json"
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
    print(f"receipt: {out}")


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("optimize_replay_seo_5eHz6PjGxaA.py", supported="Historical metadata update must be reissued as a reviewed package and applied through the Gateway.")

