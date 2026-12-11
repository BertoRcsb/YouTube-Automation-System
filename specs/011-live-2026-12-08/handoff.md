# Handoff — Spec 011 (preparar a live de 2026-12-08, N1)

Data: 2026-12-08 · Estado: **preparada localmente, nada escrito no canal**. Dono vai abrir a live mais cedo que o normal.

## Spec (N1)
Objetivo: pacote da live de hoje pronto para `live ativa` · Por quê: live antecipada hoje · Pronto quando: pacote PREPARED com pesquisa COMPLETA, título com gancho escolhido pelo dono e capa definida · Restrições: só local; `live ativa` é ordem separada.

## Feito
- `daily 'preparar a live' --cenario 'Everon no inverno'` → sessão `2026-12-08-1`, estado `PREPARED`.
- Pacote: `storage/live_sessions/2026-12-08-1/packages/live-5b7731a3….json`.
- Pesquisa `COMPLETA`: 10 BR + 10 internacionais, 25 vídeos próprios.
- Descrição 3485 bytes, 14 hashtags minúsculas, 29 tags.

## Pendente
- (RESOLVIDO) Título do dono: "Quanto tempo um esquadrão aguenta no inverno de Everon? | Arma Reforger PS5 AO VIVO" → pacote `live-ee35105e….json`.
- Capa: geração automática caiu em `FALLBACK_PROMPT` (Gemini indisponível, OpenAI sem créditos); prompt do banco (bunker, "HORA DA OPERAÇÃO") não combina com inverno. Sem capa anexada, `live ativa` usa a capa atual (`keep_current`). Atenção: trocar título refaz o pacote e solta capa anexada; anexar thumbnail depois do título.
- (RESOLVIDO 17:30) Capa do dono "QUANTO TEMPO / VOCÊ AGUENTA?" (1344x756 → 1280x720 JPEG) anexada: `thumbnail-owner.jpg`, válida.
- Próximo: `daily 'live ativa'` só com ordem do dono; depois `daily 'live finalizada'`.

## Prompt de retomada
"Retome specs/011-live-2026-12-08/handoff.md: sessão 2026-12-08-1 preparada; falta título e capa, depois aguardar `live ativa`."

## live ativa (2026-12-08 17:31, ordem do dono)
- Status `VERIFIED`, live `l78A3j86HPg`, capa `custom`, readback de metadados e capa conferidos; sessão em `LIVE_ACTIVE`. Se interrompido, retomar a mesma sessão/ordem; não registrar segunda ordem.
- Próximo: ao terminar, `daily 'live finalizada'` (conferir `daily status`; o Short de 2026-12-09 12:00 já está agendado: lJHL3fUj-74).

## live finalizada (2026-12-08 ~20:38–21:xx)
- VOD próprio 4216 s (70 min) 1080p60; automático: `SEM_TRECHOS_ELEGÍVEIS`, nada agendado.
- Revisão por quadros dos picos; dono pediu "separe todas, publico manualmente" → `daily 'live finalizada' --session-id 2026-12-08-1 --no-publish --trecho 00:16:05-00:16:45 --trecho 00:14:22-00:14:52 --trecho 00:17:55-00:18:35` → `LOCAL_READY_FOR_REVIEW`, shortfall 0. **Nada publicado.**
- Arquivos 1080x1920 60fps em `storage/live_sessions/2026-12-08-1/social/`:
  - `14fe52854d1e593d1eed.mp4` 16:05–16:45 base atacada ("O Victor caiu!"), 40 s
  - `86b76ccb6e3fc0c47510.mp4` 14:22–14:52 inimigo na rua, 30 s (título automático quebrado: "Corte: aguardando revisão editorial")
  - `7d80f9f19355a1d6d67e.mp4` 17:55–18:35 granadas na neve, 40 s
- Agenda: 09/12 12h já tem `lJHL3fUj-74`; teto 1 Short/dia.
- Próximo: dono publica manualmente; ou ordena `publicar` com os itens da sessão.

## publicar (2026-12-08 ~21:00–21:05, ordem do dono: "publicar todos um em cada hora diferente"; 1 hoje 23:30, outros amanhã a critério)
- Títulos sugeridos aprovados pelo dono, gravados em `daily.json` (backup no scratchpad) e nas legendas `social/*.json`. O 86b76… tinha descrição provisória e 1 tag → descrição reescrita e tags iguais às dos outros.
- SCHEDULED (readback de título e tags conferido, privados até a hora):
  - `lFPVldVlrsA` base atacada → 2026-12-08 23:30 BRT
  - `pGQe4rznRTE` granadas → 2026-12-09 16:00 BRT
  - `NWyh05dX9YI` inimigo na rua → 2026-12-09 19:00 BRT
- Fura de propósito o teto de 1 Short/dia (ordem do dono). 09/12 tem 3 Shorts (12h morteiro, 16h, 19h).
- Sessão `CLEANED`. Tarefa manual do Studio: "Vídeo relacionado" → https://youtu.be/l78A3j86HPg nos 3.
- (RESOLVIDO ~21:15, ordem do dono) Descrições de lFPVldVlrsA e pGQe4rznRTE reescritas via videos.update (só snippet); readback: descrição igual, título e tags inalterados, privados, publishAt mantido. Snapshot anterior no scratchpad `backup/desc_snapshot.json`.
