"""Editorial live description in the approved voice (molde da live de 28/11).

Fixed sections carry voice and generic calls to the chat; every factual claim
comes from the confirmed context or from the channel's own video history.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from src.application.services.channel_links import ensure_links_block, links_block
from src.application.services.channel_profile import load_channel_profile


def _welcome() -> str:
    """Opening of the newcomer section, from the channel profile."""
    profile = load_channel_profile()
    host = f"Aqui é o {profile.host_name}. " if profile.host_name else ""
    community = f", com a comunidade {profile.community}" if profile.community else ""
    return f"{host}A transmissão é em português do Brasil{community}. "


TARGET_MIN_BYTES = 4_500
CHANNEL_STREAMS_URL = "https://www.youtube.com/channel/{channel_id}/streams"


def _bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}min{secs:02d}s"
    return f"{minutes}min{secs:02d}s"


def pick_own_videos(own_history: Sequence[dict], game: str, *, limit: int = 6) -> list[dict]:
    """Public, game-related videos of different lengths, newest first within each size."""
    tokens = {t for t in re.findall(r"[a-zà-ÿ0-9]+", game.casefold()) if len(t) > 2}
    pool = []
    for row in own_history:
        if not isinstance(row, dict) or row.get("privacy_status") not in {None, "public"}:
            continue
        video_id = row.get("video_id") or row.get("id")
        duration = row.get("duration_seconds")
        title = " ".join(str(row.get("title") or "").split())
        if not video_id or not duration or duration < 60 or not title:
            continue
        if tokens and not tokens.intersection(re.findall(r"[a-zà-ÿ0-9]+", title.casefold())):
            continue
        pool.append(
            {
                "video_id": video_id,
                "duration_seconds": float(duration),
                "title": title,
                "published_at": str(row.get("published_at") or ""),
            }
        )
    pool.sort(key=lambda r: r["duration_seconds"])
    if len(pool) <= limit:
        chosen = pool
    else:  # spread across the size range so the viewer gets different lengths
        step = (len(pool) - 1) / (limit - 1)
        chosen = [pool[round(i * step)] for i in range(limit)]
    return chosen


def live_opening_line(
    *,
    primeira_linha: str = "",
    owner_title: str = "",
    scenario: str = "",
    platform: str = "",
) -> str:
    """Primeira linha escolhida pelo dono, ou "" para manter a frase de hoje.

    Ordem: `--primeira-linha` exata; título do dono sem o sufixo após o último " | ";
    cenário do dia. Sem nenhum deles, devolve "" (o chamador usa a frase padrão).
    """
    exact = str(primeira_linha or "")
    if exact.strip():
        return exact.strip()
    on_platform = f" ao vivo no {platform}!" if platform else " ao vivo!"
    title = " ".join(str(owner_title or "").split())
    if title:
        head = title.rsplit(" | ", 1)[0].strip() if " | " in title else title
        if not head.endswith((".", "!", "?", "…")):
            head += "."
        suffix = on_platform.replace(" ao vivo", " Ao vivo", 1)
        return f"{head}{suffix}"
    cenario = " ".join(str(scenario or "").split()).rstrip(". ")
    if cenario:
        return f"{cenario[0].upper()}{cenario[1:]},{on_platform}"
    return ""


def build_editorial_description(
    *,
    display_game: str,
    platform: str,
    map_name: str,
    campaign: str,
    mode: str,
    server: str,
    hook: str,
    details: Sequence[str],
    own_videos: Sequence[dict],
    search_terms: Sequence[str],
    hashtags: Sequence[str],
    channel_id: str,
    community_call: str,
    limit: int = 5_000,
    opening_line: str = "",
) -> str:
    where = " ".join(part for part in (display_game, f"no {platform}" if platform else "") if part)
    facts = [
        f"Mapa confirmado: {map_name}." if map_name else "",
        f"Campanha desta sessão: {campaign}." if campaign else "",
        f"Modo confirmado: {mode}." if mode else "",
        f"Servidor: {server}." if server else "",
    ]
    opening = [opening_line or f"Vem acompanhar {where} ao vivo!"]
    if hook:
        opening.append(hook if hook.endswith(("?", "!", ".")) else hook + ".")
    if any(facts):
        opening.append(" ".join(f for f in facts if f))
    opening.append(
        "Chega no chat e conta por onde você começaria hoje: reconhecimento a pé, "
        "rádio na mão ou o primeiro deslocamento de veículo."
    )

    sections: list[tuple[str, str, bool]] = []  # (title, body, droppable)
    for index, detail in enumerate(details):
        text = " ".join(str(detail).split())
        if text:
            sections.append(("SOBRE ESTA LIVE" if index == 0 else "", text, False))
    if mode.casefold() == "pve" or not mode:
        sections.append(
            (
                f"CURTE PVP? TESTA O NOSSO PVE{' HARDCORE' if mode else ''}",
                "Se você curte PVP, vale testar o nosso PVE também: dificuldade e intensidade na "
                "medida certa pra sentir adrenalina de verdade, sem abrir mão da emoção do PVP "
                "quando bater a vontade. Aqui a comunidade joga por diversão, seja PVE ou PVP, e o "
                "que importa é se divertir junto.",
                True,
            )
        )
    if own_videos:
        lines = [
            "Se você está chegando agora, dá para pegar o fio da história em tamanhos diferentes. "
            "São gravações do próprio canal.",
        ]
        for video in own_videos:
            lines.append(
                f"• {format_duration(video['duration_seconds'])} — “{video['title']}”: "
                f"https://www.youtube.com/watch?v={video['video_id']}"
            )
        sections.append(("DE ONDE A GENTE VEIO", "\n\n".join(lines), False))
    sections.append(
        (
            "COMO A GENTE JOGA",
            "O foco é jogar em equipe: rádio limpo, avanço combinado e conversa com o chat sobre "
            "o que fazer a seguir. Errou o caminho, tomou emboscada ou perdeu o ponto de encontro? "
            "Faz parte do jogo e vira assunto da live. O que aparece de melhor depois vira corte "
            "e Short aqui no canal.",
            True,
        )
    )
    sections.append(
        (
            "PRA QUEM ESTÁ CHEGANDO AGORA",
            _welcome()
            + "Pode chegar no meio da operação e perguntar onde a gente está: alguém do chat "
            "responde. Se uma sigla do rádio passar rápido demais, escreve do jeito que você ouviu.",
            True,
        )
    )
    if platform.casefold() in {"ps5", "playstation 5", "ps4"}:
        sections.append(
            (
                "PRA QUEM JOGA NO PLAYSTATION",
                "Você também joga no controle? Conta qual ajuste do seu console fez diferença: "
                "zona morta do analógico, sensibilidade ou o tamanho das letras. Quem está "
                "começando no console quer saber exatamente isso antes de entrar num servidor cheio.",
                True,
            )
        )
    sections.append(
        (
            "ASSISTINDO AO REPLAY?",
            "Se teve um momento que você voltou pra ver de novo, deixa o minuto e uma frase nos "
            "comentários. Quem abrir o replay depois clica no seu minuto e cai direto na cena que "
            "você marcou, e isso ajuda a escolher o que vira corte e o que vira Short.",
            True,
        )
    )
    sections.append(
        (
            f"MAIS DO {load_channel_profile().name.upper()}",
            "A aba Ao vivo reúne as transmissões do canal: é por lá que você acha as outras noites "
            "e salva o replay pra depois. " + CHANNEL_STREAMS_URL.format(channel_id=channel_id),
            False,
        )
    )
    if search_terms:
        sections.append(("PROCURANDO POR", ", ".join(search_terms) + ".", True))

    footer = "\n\n".join(filter(None, (community_call, " ".join(hashtags))))

    def render(items: list[tuple[str, str, bool]]) -> str:
        blocks = ["\n\n".join(opening)]
        for title, body, _ in items:
            blocks.append(f"{title}\n\n{body}" if title else body)
        return "\n\n".join([*blocks, footer])

    items = list(sections)
    text = render(items)
    limit_without_links = limit - _bytes(links_block()) - 2
    while (
        _bytes(text) > limit_without_links
    ):  # drop whole optional paragraphs, never cut mid-sentence
        for position in range(len(items) - 1, -1, -1):
            if items[position][2]:
                del items[position]
                break
        else:
            break
        text = render(items)
    return ensure_links_block(text, limit=limit)
