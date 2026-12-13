# Tarefas 002

Legenda: `[P]` = pode rodar em paralelo. Cada tarefa traz o requisito e o critério que a valida.

## Pendente do dono
- [x] **T000** — D-05 confirmada em 2026-12-01: `otimização máxima` sempre troca a thumbnail.
- [ ] **T000b** — Fornecer os PNGs oficiais transparentes `assets/branding/logo_ps5.png` e `logo_arma_reforger.png`. Bloqueia a parte "com logos" do CA-06.

## Base: testes que falham antes
- [x] **T001a [P]** — `test_daily_research_failure.py` (CA-01).
- [x] **T001b [P]** — `test_daily_title.py` (CA-03), `test_term_core.py` (CA-02 com fixture, CA-13).
- [x] **T001c [P]** — `test_publication_schedule.py` multi-horário (CA-05).
- [x] **T001d [P]** — `test_daily_commands.py`: `--trecho`, `--cenario` e `o cenário de hoje é`.
- [x] **T001e [P]** — `test_detect_moments.py` (CA-14), `test_daily_social_pack.py` (CA-08), `test_daily_art_layout.py` (CA-06), `test_short_cover_publication.py` (CA-07), `test_publish_isolation.py` (CA-10 unitário: falha isolada e sem segundo upload).

## Preparação da live
- [x] **T002 [P]** — RF-01: retry só de `collect_daily_research`, mensagem e traceback, `research_status` no relatório, aviso na CLI. → CA-01
- [x] **T003 [P]** — RF-03: `--cenario` e a ordem `o cenário de hoje é` → `context.scenario` + `description_details`. → CA-02
- [x] **T004** — RF-02: `term_core()`, `niche_layers` em `youtube_seo.yaml`, guarda de modo e `term_coverage`. → CA-02, CA-13
- [x] **T005** — RF-04: `daily_title.py` (agente, gate, template com aviso sem bloqueio). Depende de T004. → CA-02, CA-03
- [x] **T006a [P]** — RF-08: `scripts/measure_thumbnail_layout.py` e `config/knowledge/thumbnail_layout.yaml` medidos nas duas referências.
- [x] **T006b** — RF-08: `compose_final` usando o gabarito e os logos por hash. Depende de T006a. → CA-06

## Pós-live
- [x] **T007 [P]** — RF-07: `times` no YAML e reescrita de `assign_slots` por sequência (dia, horário). → CA-05
- [x] **T008 [P]** — RF-11: `_render_linear` em slow/CRF 16; o Short e o VOD já estavam corretos. Teste `test_long_render_uses_quality_encode_settings`. → CA-09
- [x] **T009** — RF-05 e RF-06: `_rank_short_moments` (dono → fala → energia, dedupe ≥ 50%), `enable_whisper=True` no pós-live, `owner_segments` fora do hash da análise, `moment_source` no candidato. Testes `test_short_moments_rank_*` e `test_owner_segment_beyond_source_is_rejected`. → CA-04, CA-14
- [x] **T010** — RF-09: `short_cover` + `thumbnail_path` no pacote do Short; 4xx em `set_thumbnail` não bloqueia (`publish_candidate`). Depende de T006b. → CA-07
- [x] **T011 [P]** — RF-10: `daily_social_pack.py` com recode explícito e legendas. → CA-08
- [x] **T012** — RF-12: isolamento por item em `daily_workflow.publish`. Depende de T007 e T010. → CA-10
- [x] **T013** — RF-13: `otimizar o vídeo` gera a arte (`daily_art`), salva o snapshot da capa atual e aplica `set_thumbnail` com readback. Se a geração falhar, entrega o prompt e aplica só os metadados. Depende de T006b. → CA-11

## Fechamento
- [x] **T014** — Atualizar `origins.md` (agenda, trechos, cenário, capa de Short opcional, pacote para redes, D-05 se confirmada), `README.md` e `AGENTS.md`.
- [x] **T015** — CA-12, no escopo alterado: todos os testes das áreas tocadas passam. Na suíte completa, 2.396 testes passam e 29 falham fora do escopo (gate do pipeline legado, arquitetura de gateway já existente, classificador de erros, FFmpeg sem quadro), mais 19 erros dos testes que exigem Postgres. `ruff` e `mypy` estão limpos nos arquivos novos; nos alterados, só restam erros que já existiam.
- [ ] **T016** — Validação real, somente com a ordem do dono:
  - CA-04, CA-08 e CA-09 com `--no-publish` na live de 01/12;
  - depois CA-10, observando a cota (cerca de 1.600 unidades por upload, mais 50 por thumbnail);
  - CA-11;
  - CA-02 na próxima live.

## Dependências
- T001* → todas as tarefas de implementação.
- T004 → T005.
- T006a → T006b → T010.
- T007 + T010 → T012.
- T006b → T013.
- (T002…T013) → T014 → T015 → T016.

## Nota de implementação (2026-12-01)
- T001 foi feito por tarefa: cada teste foi escrito e visto falhar antes do código. Os arquivos de teste ficaram com estes nomes: `test_daily_title.py`, `test_daily_art_layout.py`, `test_daily_short_cover.py`, `test_daily_social_pack.py`, `test_publication_schedule.py`, `test_daily_commands.py`, `test_daily_media_service.py`, `test_daily_publication_service.py`, `test_daily_optimize.py` e `tests/integration/test_daily_workflow.py`.
- O isolamento por item (T012) já existia em `daily_workflow.publish`. Faltava só a mensagem do erro, que foi acrescentada.
- Pendente: T016 (validação real) e os PNGs oficiais dos logos (T000b).
