# Spec 004 — Capa diária da live no molde épico

> Nível N2 · Data: 2026-12-04 · Estende as specs [001](../001-live-ponta-a-ponta/spec.md) (RF-05) e [002](../002-live-derivados-sem-parada/spec.md) (RF-08).
> Ordem do dono (2026-12-04): a thumbnail da live deve ter a qualidade das capas já aprovadas (fotorrealista, épica, heroica, dark triunfante, de combate ou de virada de vida), com informação, encorajamento e curiosidade; um prompt novo por dia, no molde já usado várias vezes. A IA desenha cena, texto e logos. Um LLM escreve o prompt do dia.

## Por quê

- `daily_art.py` lia `images[0].data`, mas `GeneratedImage` só tem `image_bytes`: a capa automática nunca era gerada e o fluxo caía sempre no prompt.
- O prompt diário pedia "sem letras, logos, combate ou incêndio", o oposto do molde aprovado.
- Não havia memória entre lives: `storage/live_sessions/` é limpo e a checagem de novidade rodava no vazio.

## O quê / pronto quando

1. Com provider disponível, `preparar a live` grava `thumbnail-auto.jpg` (1280×720, ≤2 MB) e a anexa ao pacote.
2. O prompt do dia traz cena heroica/combate, até três linhas de texto exatas, logos PS5 + ARMA REFORGER e a faixa do servidor.
3. Cena e headline mudam de um dia para o outro e não repetem as das últimas 5 capas do ledger.
4. Sem provider ou cota, o status é `FALLBACK_PROMPT` e o prompt completo fica em `thumbnail-prompt.md` (nunca capa feita de frame).
5. O histórico de capas fica em `storage/learning/live_thumbnails.json` e sobrevive à limpeza.
6. Nada é escrito no YouTube: aplicar a capa continua preso a `live ativa`.

## Regras da copy do dia

- Até 3 linhas em maiúsculas: linha 1 (≤3 palavras), linha 2 (≤3 palavras, a maior), linha 3 (≤5 palavras).
- Gancho, pergunta ou encorajamento. Nada que afirme resultado não confirmado (vitória, morte, derrota).
- Clima: `heroico`, `dark_triunfante`, `combate` ou `virada_de_vida`.

## Restrições

- Sem mudança nos gates de autorização, idempotência, rollback ou readback.
- Shorts, cortes e gameplay mantêm a regra anterior (IA só gera cena; texto e logos compostos).
- A atestação da capa épica marca `text_by_ai=true` e `official_logos_verified=false`: o dono confere texto e logos ao revisar.

## Suposições (a confirmar)

- "Troca-vida" foi lido como cena de virada de vida: o jogador num momento em que tudo muda (uma vida só, um ponto sem volta).
- Os logos PS5 e ARMA REFORGER saem da própria IA, como nas capas aprovadas; sem arquivos oficiais em `assets/branding`, não há como atestá-los.
