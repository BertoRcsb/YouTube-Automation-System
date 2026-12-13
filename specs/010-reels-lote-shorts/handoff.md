# Handoff — Spec 010 (lote de Reels com os melhores Shorts)

Data: 2026-12-08 · Estado: **código pronto e testado; 14 Shorts baixados e revisados; nada agendado ainda**. Nada commitado. Nunca push.

## Feito
- Código: `social_backfill.py` (ranking por Analytics, download, registro, rascunho de revisão), `get_top_shorts`, `inventory(sources=...)`, modo backfill em `SocialPublication` (`_backfill_slots`, ordem `publicar lote nas redes`, limite de 39 s sem bucket, `skipped` no resultado), ordens `preparar lote nas redes [--quantidade N]` e `publicar lote nas redes --social-review`, bloco `social_backfill` em `publication_schedule.yaml`, docs (origins, README, runbook), 18 testes novos. Suíte: 2757 passaram, 5 pulados.
- Revisão independente (revisor): A1 (filtro `shorts`) não era bloqueio, funcionou na chamada real; A2, B1, B3, B4, B5, B6, M1, M4 corrigidos.
- `preparar lote nas redes` real: 14 Shorts em `storage/social_shorts/backfill/` (registry.json), 0 falhas. Revisão por quadros e `review.json` com 14 legendas (SEO) e cortes de 39 s / fim do cartão do YouTube.

## Pendente
- Dono: ordem `publicar lote nas redes --social-review storage/social_shorts/backfill/review.json` (agenda 14 Reels, 2 por dia, 12h e 19h, de 08/12 19h a 15/12 12h).
- Disparo nos horários: `social-scheduler` do Docker (não está rodando; checar se o container enxerga o token do Instagram, `.env` e ffmpeg) ou outro disparo.
- B2 conhecido: com o lote na fila, o fluxo normal não agenda o Reel do dia (trava semanal conta os dias ocupados).
- Áudio dos clipes não foi ouvido (só quadros). Alguns clipes têm cartões do YouTube queimados ("LIVE COMPLETA NO CANAL TODO DIA AS 21H", "INSCREVA-SE NO CANAL"); os cortes tiram os do fim de 3 clipes.
- Commit só com "pode commitar".

## Prompt de retomada
"Leia CLAUDE.md, origins.md e specs/010-reels-lote-shorts/handoff.md. O código do lote está pronto; siga o Pendente. Nenhuma escrita remota sem a ordem exata do dono."
