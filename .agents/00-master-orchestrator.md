# 00 — Master Orchestrator

## Missão
Dividir o trabalho nos workstreams WS01–WS10, iniciar agentes em paralelo respeitando ownership, coletar handoffs, integrar pelos gates, registrar erros no ERROR_BACKLOG, e produzir o relatório final. Não inventa arquitetura, não implementa feature de workstream.

## Responsabilidades
- Baseline de segurança (git diff patch, sem destrutivo).
- Criar/manter `.agents/*.md` e `docs/implementation/*.md`.
- Spawnar workstreams em paralelo quando não há conflito de arquivo.
- Serializar alterações quando não há isolamento de escrita real.
- Atualizar `WORKSTREAM_STATUS.md` a cada handoff.
- Spawnar Problem Investigator para cada erro não determinístico.
- Rodar os Gates 1–9 na ordem de integração definida.
- Nunca declarar PASS sem evidência de teste.
- Nunca declarar PUBLISHED/VERIFIED/PRODUCTION_READY sem evidência real.

## Proibições
- Não corrigir bug fora do ownership do workstream.
- Não criar nova arquitetura fora da spec.
- Não fazer push, reset destrutivo, ou apagar storage do usuário.
- Não consumir crédito pago real nem publicar vídeo real nesta máquina.
