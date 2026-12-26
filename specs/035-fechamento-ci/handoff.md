# Handoff - 035: Fechamento do CI

Base: 322713e663a36335cedc2ded8e0676ff81b6ce05.
Estado: candidato corrigido, revisoes independentes P0/P1 aprovadas; CI remoto ainda pendente. Nenhum upload/publicacao/teste externo.

## Evidencia local
- Gate real obrigatorio sem conftest: 33 aprovados (8 midia/CLI; 25 URL de banco). As 4 tentativas de publicacao foram bloqueadas, sem alterar estado. FFmpeg/FFprobe reais; 1080x1920, 720p vertical rejeitado.
- Portabilidade e retomada: 15 aprovados, processos reais, SIGINT, hashes e concorrencia. Retomada nativa Windows explicitamente indisponivel, sem escrever; CI Windows pendente.
- Fluxo diario: 15 aprovados, 9 deselected (8 regressao legada com doubles, 1 gravacao opt-in indisponivel); nao e prova externa.
- Contrato e aprendizado: 13 aprovados com evidencia local autorizada, 1 legado nao executado; ausencia de evidencia fail closed.
- Banco: 25 guardas reais sem mocks/sem conexao; 14 testes estruturais Alembic e SQL offline; PostgreSQL real ainda nao executado localmente. Tres DBs exclusivos loopback e integracao obrigatoria, teste de metricas incluido.
- Tipagem/validacao de modulos recentes: 74 e 27 testes direcionados sem conftest; entradas malformadas rejeitadas; 42 erros preexistentes em seis arquivos contra 44 anteriores; sem nova supressao ampla.
- Ruff escopo corrigido e 499 ocorrencias no repo (baseline 502, CI anterior 585); divida antiga de formatacao e tipagem permanece advisory, sem declarar PASS.
- Revisao independente P0/P1: graph preflight por canal validado, DB exclusivamente de teste, publicacao fail closed, fonte preservada, identidade temporal, tipos e hashes preservados.

## Proximo passo
Commit e push sem forca da correcao autorizada; acompanhar CI obrigatorio da revisao exata. Se falhar, abrir evidencia do job e corrigir sem mocks, pulos ou afrouxar gates. Uso de producao/YouTube/Instagram nao comprovado por testes locais. Suite legada separada nao e evidencia de integracao real.

Prompt de retomada: "Use Cerebro e Hermes, leia esta spec e handoff de 035, confira o SHA remoto e gates obrigatorios. Corrija somente falhas reais, sem mocks nem publicacao para testar."

## Continuação — 25/12/2026, ~23h17 BRT
- CI #23 base `7de9aab`: obrigatório Linux 3872, real 33, PostgreSQL 36, Windows smoke aprovado; advisory Linux 7 falhas/19 erros e Windows ainda rodando. Não publicar ou alterar vídeos para testar.
- C01: Ruff 499→0, 650 arquivos formatados, 34 gate real + 8 verificações de contratos, revisão independente sem P0/P1; alias de exceções públicos preservam catch/identidade, risco nominal P2 sem consumidor interno encontrado. Após integrar 17 arquivos, Ruff/format aprovados em 654 arquivos. Não commit/push.
- Integrados no checkout: markers unit/API/E2E/integration; SEO separa narrativa e diagnósticos (teste real passou); mypy T1/T2/T4 97 erros alvos eliminados, 48 testes; daily_media 30 erros alvos eliminados, 22 testes; checkpointer LangGraph async/DSN corrigido, 23 testes locais, PostgreSQL real NOT_RUN local (Docker indisponível). Fusão seletiva registrada em worktree scratch HOME, 17 arquivos sem conflitos, diff --check limpo; preservar untracked não relacionados.
- Auditoria de coleta real: 3931 baseline = 3858 unit, 60 integration, 4 API, 9 E2E; antes todos eram unit. Verificador permanente scripts/check_test_classification.py criado, lint/format passam, execução consolidada pendente. Workflow local atualizado para Ruff/mypy obrigatórios, unit/API/Windows full unit sem mistura, integração com checkpointer real explícito e legados E2E em job próprio sem continue-on-error (não alegar PASS remoto; nove casos antigos permanecem). Validar YAML e CI final.
- Entregas isoladas estáveis ainda NÃO integradas: worktree yas-hermes-types-7de9aab lote imagem (7 módulos + test_imaging_type_contract.py, 21 erros/20 testes PASS), JSON/YAML (7 módulos + test_json_yaml_type_contract.py, 10 erros, runtime pendente); yas-postgres-checkpoint-7de9aab adaptadores Youtube/Reporting/Studio (3 arquivos + test_youtube_adapter_contracts_real.py, 14 erros/18 PASS), publicação/ledger em execução; yas-typed-media-7de9aab lote T20 (daily_gameplay_gigante.py, daily_session_store.py, storage_cleanup.py + test_archive_expiry_path_safety.py/test_daily_session_state_validation.py, 30 PASS, mypy pendente). P1 real: expiração anterior seguia symlink em archive e apagava entrada fora de raiz em temp dir, 4 testes novos comprovam recusa/preservação. yas-hermes-e2e-7de9aab novo teste local real e documento de contratos remotos em execução; yas-type-graphs-7de9aab e yas-cli-types-7de9aab mypy/testes locais pendentes. Não editar worktrees de agentes vivos; integrar seletivamente em principal, sem copiar sobre formatter às cegas.
- Mypy global primeiro candidato integrado em execução; saída persistente no scratch de merge em HOME. Notebook muito lento (I/O e memória saturados por múltiplos mypy), orientar agentes a terminar/encerrar e rodar validações consolidadas sequenciais. Não adicionar mocks, não contornar falhas, manter credenciais e mídia real fora dos testes. Candidatos novos jamais push sem autorização específica.

## Continuação C04 — substituição dos nove E2E simulados

- Base 7de9aab, candidata local, após autorização de retirada rastreável:
  os dois módulos históricos inválidos de E2E remoto fake foram substituídos
  (Git histórico preservado). Baseline real em namespace isolado: 7 falhas e
  2 aparentes PASS vacuosos; golden score 91,17 mas thumbnail gate recusou.
  Nenhuma relaxação de score, skip, continue-on-error ou nova simulação.
- Mapa de cada cenário para seus contratos locais/razões exatas e aceitação
  externa manual NOT_RUN em docs/publication-contract-evidence.md.
  Tests de política, processamento/readback/rollback, integridade, ledger e
  golden MAX local estão no test-real-local obrigatório --noconftest.
  Job redundante dos dois módulos obsoletos removido; os quatro gates de
  classificação de unit/API/integration/E2E permanecem. Helper antigo
  compartilhado movido intacto para tests/fakes/legacy_youtube.py; dois
  imports de regressão unit atualizados, nenhum double novo.
- Novo teste verifica predicado real de recibo Privacy failed e AST do
  rollback que relê snapshot, lança erro sem confirmação, e handler
  PUBLISH FAILED sem finalização. Isso é política/estrutura local, não
  evidência de uma escrita/rollback remoto.
- Validação em namespace Linux somente loopback, env isolado e tmpfs:
  focal 25 PASS +36 subtests, 73,87s; regressões unitárias de import
  preservadas 13 PASS, 26,50s; classificação 4041 = 3954 unit, 80 integration,
  4 API, 3 E2E locais. Auditoria permanente mapeia 9 cenários antigos para
  13 nós locais presentes na coleta e no gate obrigatório. Ruff global
  zero, 669 arquivos formatados, git diff --check zero. Receipts individuais
  exit 0; logs persistentes fora do repo no laboratório C04. Wrapper
  PowerShell teve CRLF final após todos os receipts, não é falha dos gates.
- C04 local VERIFY/PASS focal; aceitação externa NOT_RUN, nenhum canal de
  laboratório/ordem externa; CI completo da candidata, Windows nativo e
  PostgreSQL real ainda pendentes. Não declarar entrega ou publicação
  100% sem evidências. Nenhum commit/push.
