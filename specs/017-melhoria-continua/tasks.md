# Tarefas — spec 017 (lotes locais; escrita remota só pelas ordens da CLI)

## Lote 0 — Contrato
- [ ] T0.1 spec.md, plan.md, research.md, data-model.md, tasks.md, quickstart.md, handoff.md.
- [ ] T0.2 `.specify/memory/roadmap.md`.
- [ ] T0.3 `origins.md`: seção da spec 017, ordens novas, regra de capa única, sem `channel_audit`.
- [ ] T0.4 `README.md`, `AGENTS.md`, `docs/AGENTS_NOTES.md`, constituição (v1.1).

## Lote 1 — Capas pelo Codex
- [ ] T1.1 `CodexCliImageProvider` + testes (sucesso, recusa, timeout, arquivo ausente).
- [ ] T1.2 `registry.py`: provider sem segredo; padrão `codex,gemini,openai`; testes.
- [ ] T1.3 `daily_epic_prompt.py`: variantes `live|video|short`; testes.
- [ ] T1.4 `_optimize_art` usa o gerador novo e todos os providers.
- [ ] T1.5 `daily_thumbnail_ledger.py`: `provider`, `image_sha256`, `style_version`.

## Lote 2 — Capas em lote
- [ ] T2.1 `daily_cover_audit.py` (listar, baixar, dhash, classificar) + `covers.json`.
- [ ] T2.2 ordens `auditar as capas`, `preparar capas`, `aplicar capas` em `parse_order`.
- [ ] T2.3 ramo `thumbnail_only` completo (ordem, snapshot, readback com repetição, desfazer).

## Lote 3 — Coleta
- [ ] T3.1 `medir o canal` real (CA-12 da spec 007).
- [ ] T3.2 busca, tráfego e retenção do Analytics nos ledgers; teste de impressões e CTR.
- [ ] T3.3 `medir redes` com janelas de 24 h, 7 e 28 dias.
- [ ] T3.4 `CreditBudgetGuard` com teto mensal e diário persistido (`credits.json`).
- [ ] T3.5 ranking por coorte (`video_ranking.py`).

## Lote 4 — Aprendizado
- [ ] T4.1 experimento por mudança aplicada.
- [ ] T4.2 `evaluate_promotion` ligado; desfazer por piora crítica.
- [ ] T4.3 `learned_patterns.yaml` lido pela geração (SEO, capa, Shorts, Reels).
- [ ] T4.4 `KnowledgeBase` consertado.

## Lote 5 — Ordem permanente e rotina
- [ ] T5.1 `autorizar melhoria contínua` / `pausar melhoria contínua`.
- [ ] T5.2 `melhorar o canal [--sombra]` e relatório diário.
- [ ] T5.3 `otimizar o vídeo`: separar preparar de aplicar.

## Lote 6 — Time
- [ ] T6.1 Instalar o Hermes (login fica com o dono).
- [ ] T6.2 Skill `canal-melhoria-diaria`.
- [ ] T6.3 Tarefa agendada diária e reserva por timer.

## Lote 7 — Lacunas de prontidão (plano aprovado em 2026-12-11, Adendos 4 e 5)
- [x] T7.1 Filtro de jogo e letreiro do título nas caixas do Gemini (`daily_cover_flow.py`: `belongs_to_game`, `title_headline`, letreiros sem repetição no lote) + testes.
- [x] T7.2 Skill aprendizado-experimentos: `learning/experiment_loop.py` (`open_after_apply`, `close_due`, `AnalyticsMetricsSource`; 7 dias antes × 7 dias depois, canal como controle) + testes.
- [x] T7.3 Skill mercado-que-funciona: `market_study.py` (`study_market`, outliers por views/hora, padrões candidatos, vidIQ no teto, `market_hints`) + testes.
- [x] T7.4 Skill capas-que-funcionam: `thumb_market.py` (`visual_profile`, `study_thumbnails`, `thumb_hints`; só Pillow/NumPy; nunca falar do NVG) + testes.
- [x] T7.5 Skill seo-videos-publicados: ordens `preparar otimização do vídeo` / `aplicar otimização do vídeo` em `daily_commands.py` (com `latest.json` e conferência de hash) + testes.
- [x] T7.6 Ligar T7.2–T7.4 a `melhorar o canal` e à ordem `estudar o mercado`; dicas no `prompt.md` da caixa; relatório diário.
- [x] T7.7 Skills em `.claude/skills/` e `.hermes/skills/` (aprendizado-experimentos, mercado-que-funciona, capas-que-funcionam, seo-videos-publicados).
