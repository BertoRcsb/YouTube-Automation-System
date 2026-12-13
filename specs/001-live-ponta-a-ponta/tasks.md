# Tarefas 001

## Fase 4 — Tarefas

1. **T001** — Gravar `.specify/memory/constitution.md` e `specs/001-live-ponta-a-ponta/{spec,plan,tasks}.md`.
   - Verificar: arquivos criados.
2. **T002 [P]** — Testes que falham antes:
   - `test_daily_commands.py` (CA-06);
   - casamento da live (CA-02);
   - `test_daily_vod.py`;
   - `test_publication_schedule.py`;
   - `test_daily_optimize.py` (CA-05);
   - `test_live_description_editorial.py` (CA-01);
   - `test_daily_graph.py` (CA-04).
3. **T003** — `parse_order`, extrator de link e `--no-publish`. Erros com mensagem.
   - Req: RF-03, RF-07, RF-08, CA-06.
4. **T004** — Casamento da live por `prepared_at`.
   - Req: RF-02, CA-02.
5. **T005** — Descrição editorial e validadores.
   - Req: RF-01, CA-01.
6. **T006** — `daily_vod.py`.
   - Req: RF-03.
7. **T007** — `publication_schedule.py` e o YAML.
   - Req: RF-04.
8. **T008** — Integração da thumbnail: studio, variação, dHash, atestação e correção da OpenAI.
   - Req: RF-05.
9. **T009** — `daily_graph.py`, com os grafos `prepare` e `post_live` reusando `live_nodes`, e metadados dos derivados a partir da transcrição e dos eventos.
   - Req: RF-01, RF-03, CA-03.
10. **T010** — `daily_publish_graph.py` e `register_existing_video`. Correção do gate morto em `daily_workflow.py:962`.
    - Req: RF-02, RF-04, RF-06, RNF-01, CA-04, CA-05.
11. **T011** — `DailyWorkflow` e CLI invocando os grafos.
    - Req: todos.
12. **T012** — Atualizar `origins.md`, `README.md` e `AGENTS.md`.
    - Req: D-03.

Dependências: T001 → T002 → (T003, T004, T005, T006, T007, T008, que podem rodar em paralelo) → T009 → T010 → T011 → T012.

---

13. **T013** — RNF-02/RNF-03/CA-07: cota de imagem, limite de 3 tentativas, gate de título genérico, rastreabilidade, pytest+lint+typecheck.
