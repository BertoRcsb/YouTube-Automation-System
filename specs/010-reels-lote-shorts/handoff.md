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

## Atualização 2026-12-11 — lote e capas
- 14 Reels agendados (08/12 19h a 15/12 12h); 6 publicados até 10/12 22h51 (links no `state.json`). O laço `scripts/social_loop.sh` morre se o WSL reiniciar (aconteceu em 09/12 01h24; religado em 10/12 22h42). Ordem nova `cancelar lote nas redes` (arquiva itens não enviados; testada).
- Capas dos 14 Reels: `storage/social_shorts/capas/<video_id>.png` (1080x1920). Imagens base geradas pelo Codex CLI logado no ChatGPT do dono (`codex exec` com a skill imagegen; ~2 min cada; `base/`), título e linha "ARMA REFORGER · PS5" compostos por `PIL` (script no scratchpad da sessão, fonte Ubuntu Condensed Bold com desgaste). Uma capa (t3Sbmz5s4J0) veio do Canva (outro tipo de fonte). Sem logos oficiais PS5/ARMA (arquivos ausentes em `assets/branding`). O filtro do ChatGPT bloqueou o prompt de "inimigos agrupados" (violência); reescrito como observação tática.
- Capa só pode ser aplicada pelo app do Instagram ("Editar capa"); a API exige URL pública (sem bucket).

## Atualização 2026-12-11 01h50 — republicação com capa embutida
- Ordem do dono: republicar os 15 agora com a capa como 1º quadro do vídeo (`backfill/final/<id>.mp4`, 2 quadros de capa + clipe; Ma523p/msXcYw cortados em 38,9 s). Código novo: `--republicar` (arquiva registros anteriores como `SUPERSEDED`, mantém evidência de "primeira publicação feita") e `--agora` (todos vencem na próxima passada). Estado anterior guardado no scratchpad (`state-before-republish.json`).
- Resultado: os 15 `PUBLISHED` (links no `state.json`). 3 itens exigiram reconciliação manual: `GGw7KYozOEg` (contêiner já `PUBLISHED` na Meta; o código não trata `status_code=PUBLISHED` do contêiner → ficou `SUBMITTED`; apontei `remote_id=media:18095594225239314`), `cqpOzx4Qa3Y` e `msXcYwXTFzs` (REJECTED sem causa registrada; nova tentativa manual criou o contêiner e o laço concluiu).
- Duplicatas no perfil (API não apaga mídia): 6 Reels antigos sem capa, a apagar pelo app: Dgq8N7vOcI9, DgtNfMeNIos, DgykzcJMvfM, Dgyk3b5PqA9, Dgyk75tBuHr, DgylAaXOjSG.
- Pendências técnicas: tratar contêiner `PUBLISHED` em `direct._read_instagram`; guardar a mensagem de erro quando um item vira `REJECTED`; o laço leva >5 min por passada com muitos itens; rodar a suíte completa depois das últimas mudanças (só os testes sociais foram rodados).

## Prompt de retomada
"Leia CLAUDE.md, origins.md e specs/010-reels-lote-shorts/handoff.md. O código do lote está pronto; siga o Pendente. Nenhuma escrita remota sem a ordem exata do dono."
