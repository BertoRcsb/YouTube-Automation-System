# Spec 010 — Lote de Reels com os melhores Shorts já publicados (N2)

Ordem do dono (2026-12-08). Plano aprovado em `~/.claude/plans/vamos-alterar-o-fluxo-velvety-yao.md`.

## Spec

**O quê.** Um segundo fluxo, temporário e separado do fluxo normal, que leva para o Instagram os **melhores Shorts já públicos do canal** (por views no YouTube Analytics), como Reels, sem esperar a "equalização" com o Short do dia.

**Por quê.** O fluxo normal (`publicar nas redes`) só aceita Shorts renderizados pelo fluxo diário e agenda no máximo 1 Reel por dia e 7 por semana. O perfil do Instagram ficaria dias sem conteúdo.

**Quando o fluxo normal estiver equalizado** (o Short do dia sai no YouTube e no Instagram no mesmo dia), este fluxo deixa de ser usado. O fluxo normal não muda.

**Pronto quando:**
- CA-1 `daily 'preparar lote nas redes' [--quantidade N]` lista os N melhores Shorts públicos do jogo do dono (padrão Arma Reforger), só os do canal autorizado, e baixa cada um para `storage/social_shorts/backfill/`. Só leitura no YouTube; nenhuma rede é escrita.
- CA-2 Cada arquivo baixado tem hash registrado, é 9:16 com áudio e tem o dono (`channel_id`) conferido ANTES do download.
- CA-3 O lote não entra no inventário do fluxo normal: o agendador automático (`publicar nas redes`) nunca publica um Short do lote com a legenda automática.
- CA-4 `daily 'publicar lote nas redes' --social-review <arquivo>` agenda, só no Instagram, 2 Reels por dia nos horários de `social_backfill.times` (padrão 12:00 e 19:00, America/Sao_Paulo), a partir do próximo horário livre, sem repetir Short já registrado e sem colidir com outro post agendado.
- CA-5 Sem bucket de entrega, um Reel acima de `instagram_max_seconds` (39 s) é recusado antes de qualquer envio.
- CA-6 A ordem registra um pacote `READY_FOR_REVIEW` com mídia e hash, e o item só vira `PUBLISHED` com a leitura de volta da Meta.
- CA-7 O fluxo normal, com suas travas (1 por dia, 7 por semana, 10 na fila), continua idêntico.

**Fora do escopo.** TikTok; mudar as travas do fluxo normal; capa do Reel; medição (`medir redes` já cobre).

## Plano

Ver o plano aprovado. Peças: `get_top_shorts` no cliente do Analytics; `social_backfill.py` (ranking, download, registro e rascunho de revisão); `social_inventory.inventory(sources=...)`; modo `backfill` em `SocialPublication._prepare` com `_backfill_slots`; ordens `preparar lote nas redes` e `publicar lote nas redes`; bloco `social_backfill` em `publication_schedule.yaml`; docs.

## Tarefas

- [ ] T1 config `social_backfill` + `social_backfill_policy`
- [ ] T2 `YouTubeAnalyticsClient.get_top_shorts`
- [ ] T3 `social_backfill.py`
- [ ] T4 `inventory(sources=...)`
- [ ] T5 `SocialPublication` modo backfill (`_backfill_slots`, ordem aceita, limite de duração)
- [ ] T6 `social_commands` + `daily_commands` (ordens, `--quantidade`)
- [ ] T7 docs (`origins.md`, README, runbook)
- [ ] T8 testes e suíte completa
- [ ] T9 revisão independente e handoff
