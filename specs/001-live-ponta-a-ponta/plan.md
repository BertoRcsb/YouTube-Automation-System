# Plano 001

## Fase 3 — Plano

### Arquitetura no kernel

O fluxo diário passa a ser um conjunto de grafos LangGraph com `RunState`:

- `thread_id = session_id` (ou `opt-<video_id>`);
- checkpointer de `build_checkpointer`, com Postgres quando disponível e `MemorySaver` como reserva;
- nós idempotentes por hash de artefato.

O `DailySessionStore` continua como fonte da verdade do estado da sessão. `DailyWorkflow` vira um invocador fino dos grafos.

```
src/application/graphs/daily_graph.py (novo)
  build_live_prepare_graph:   research → seo_package → thumbnails → ready_for_review
  build_post_live_graph:      finish → fetch_vod → detect_moments* → evidence* → analyze* → review*
                              → render_shorts* ∥ render_cuts_gameplay → metadata → thumbnails
                              → ready_for_review → [no_publish? END]
  build_optimize_prepare_graph: fetch_owned_video → fetch_source → analyze_content → research
                              → seo_package(+chapters) → thumbnails → ready_for_review
  (* = nós reusados de nodes/live_nodes.py, com workspace dentro da sessão)

src/application/graphs/daily_publish_graph.py (novo; único que toca no YouTube)
  build_daily_publish_graph:  verify_order(OrderLedger) → schedule_slots → publish(DailyPublication)
                              → readback → consolidate_learning
  modos: apply_live | publish_session | apply_existing
```

### Mapa requisito → solução

| Requisito | Solução |
|---|---|
| RF-01 | Nó `seo_package`: nova `build_live_editorial_description` em `daily_research.py`, com seções do molde de 28/11 e `own_history` da sessão, redigida pelo provedor de `daily_agents.py` e com validadores. Se o provedor faltar, usa o template de `series_templates.yaml`. Tags pelo `tag_list_cost` existente. |
| RF-02 | `daily_publication.apply_live`, linhas 249-276: filtro `actualStartTime >= prepared_at - 6h`. `--wait-seconds` padrão 600 em `live ativa`. |
| RF-03 | Grafo `post_live`. `fetch_vod` (novo `daily_vod.py` sobre `ytdlp_downloader`): espera 720p ou mais, baixa para `source/`, registra o sha256 e alimenta `select_recording`. Os nós do kernel substituem `_activity_moments` na escolha dos Shorts. Corte e gameplay usam os mesmos marcadores rankeados em `daily_media`. |
| RF-04 | Novo `publication_schedule.py` com `config/knowledge/publication_schedule.yaml`. Os slots ocupados vêm de `remote_attestations` e dos agendados do canal. |
| RF-05 | Nó `thumbnails`: `ThumbnailStudio` com `Compositor` e `fidelity_gate`, usando as famílias de prompt de `build_daily_prompts`, mais rotação de variação e dHash contra as últimas 5 capas. Corrigir `OpenAIImageProvider` para `images.edit` com referências, ou desligá-lo via `provider_reference_capability`. A atestação automática substitui `--confirm-art`. |
| RF-06 | Grafo `optimize_prepare` e depois `publish` em modo `apply_existing`. Novo `DailyPublication.register_existing_video`, sem exigir sessão de live, aplicado por `publish_existing_candidate`. |
| RF-07 / RF-08 | Flag na CLI. `steps[]` guarda `message`. |
| CA-06 | `parse_order` e extrator de link reusando `VIDEO_ID`. |

### Decisões

- **D-01**: os nós do kernel embrulham os serviços diários e não reescrevem nada; segue o padrão strangler já usado em `vod_graph`.
- **D-02**: a publicação acontece num grafo separado que usa `DailyPublication` e não o legado `_run_remote`, que está bloqueado e sem `OrderLedger`.
- **D-03**: o contrato do `origins.md` é atualizado para que as ordens `live finalizada` e `otimizar o vídeo` sejam autorizadoras, e para permitir o download do VOD próprio, conforme a ordem atual do dono.

### Riscos

| Risco | Mitigação |
|---|---|
| VOD ainda processando | Polling com timeout e retomada pelo checkpoint. |
| Sem cota de IA | Prompt para o dono; corte e gameplay ficam privados, sem perda. |
| Upload duplicado | Lock por candidato, que já existe, mais idempotência por hash. |
| Live longa (cerca de 4 GB) | Download retomável e checagem de espaço antes. |

### Gates da constituição

- I a VII: atendidos.
- VIII: o custo de IA fica dentro dos tetos já configurados.
- IX: a exceção justificada é o grafo novo, porque o dono pediu o kernel LangGraph como orquestrador.

---


## Revisão independente (Analyze, 2026-12-01) — decisões que emendam o plano

- **A1 (CRÍTICO)**: `node_review`/`node_render` do kernel exigem `review_decisions.json` humano e travam a cadeia. Decisão: o grafo `post_live` reusa só `detect_markers → evidence → analyze` para ranquear momentos; renderização e revisão ficam no caminho diário (`daily_media.prepare_daily_media`), cujo `READY_FOR_REVIEW` é automático por `origins.md`. Nenhuma revisão humana é fabricada.
- **A2/A3 (CRÍTICO)**: `origins.md` será emendado (T012) com a ordem atual do dono: VOD do próprio canal (channel_id verificado, hash registrado); `live finalizada` autoriza só os itens da sessão; `otimizar o vídeo` autoriza só o vídeo-alvo (metadata+thumbnail). O `OrderLedger` de cada candidato é registrado pelo código ao término da preparação do item, não no início do grafo (TTL padrão 2h, `order_ledger.py:33`).
- **A4**: `otimizar` usa sessão sintética `opt-<video_id>`; T010 parametriza `live_id`/`_verify_package_session`.
- **A6**: `daily_vod.py` usa `-f "bv*[height>=720]+ba"` sem fallback `/b`, sem timeout de 600 s, ffprobe pós-download e `shutil.disk_usage` antes.
- **A7**: variável correta é `YTDLP_COOKIES` (`ytdlp_downloader.py:27`).
- **A8**: checkpointer LangGraph é opcional (`WORKFLOW_CHECKPOINTER`, padrão memory); a retomada de `live finalizada` vem de idempotência por artefato/hash no `DailySessionStore`.
- **A9**: casamento da live usa `state["created_at"] - 6h`, com teste de borda.
- **A10**: o gate morto está em `daily_workflow.py:962-972` (downgrade por `packaging_review` que lê chaves inexistentes); o gate legado `reject_legacy_remote_write` é outro assunto e permanece.
- **A11**: adaptador de workspace compatível com `storage_root/<live_id>/shorts_pipeline`.
- **Conflito 7**: sem arte válida, corte/gameplay ficam privados e sem agendamento (emenda ao "capa padrão" do origins).
- **T013 (novo)**: RNF-02 (cota e 3 tentativas), RNF-03 (rastreabilidade, rejeitar título genérico "atividade registrada") e CA-07 (pytest/lint/typecheck).
