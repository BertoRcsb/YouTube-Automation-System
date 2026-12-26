# 035 - Fechamento do CI sem mocks

Objetivo: corrigir CI #20 apos nova cadencia editorial sem afrouxar gates. Sem mocks, stubs, monkeypatches, resultados inventados ou skips para obter verde. Testes legados simulados nao comprovam operacao externa. Nenhuma escrita no YouTube/Instagram para testar.

## Criterios
- R1: bloqueio de render, interrupcao e retomada seguros em Linux/Windows; fcntl apenas no helper.
- R2: contrato atual preserva aprovacao explicita; aprendizagem contextualiza e limita termos historicos.
- R3: no maximo um Short/dia no canal de referencia, publicacao sem aprovacao especifica e inventario rejeitada; preservar outros perfis e lives.
- R4: banco de integracao dedicado, migracoes e testes de verdade; sem continue-on-error ocultando falhas.
- R5: testes obrigatorios Linux/Windows, banco e gate real local verdes na mesma revisao. Sem novos mocks. Lint/tipagem nos arquivos novos/alterados devem ser conferidos; a divida legada permanece explicita, nunca PASS por etapa advisory. Integracao externa indisponivel = NOT_RUN, nunca PASS.
- R6: revisao independente do diff, sem dados privados ou segredos no repo publico; push sem forca.

## Quadro Hermes portatil
| ID | Tarefa | Estado | Evidencia |
|---|---|---|---|
| T01 | Portabilidade render | IN_PROGRESS | Windows e processos reais |
| T02 | Contrato e aprendizagem | IN_PROGRESS | testes reais de dados locais |
| T03 | Fluxo diario | IN_PROGRESS | entrada real e preflight negativo |
| T04 | Banco e CI | IN_PROGRESS | PostgreSQL dedicado |
| T05 | Hermes revisao critica | IN_PROGRESS | CI #20 e lacunas |
| T06 | Revisao independente e entrega | BACKLOG | T01-T05, diff, CI candidato |

Base 322713e663a36335cedc2ded8e0676ff81b6ce05. CI #20: 13 failed/3812 passed Linux; 1 failed/15 passed Windows; 16 erros PostgreSQL ocultados na etapa advisory.

## Convergência — 25/12/2026, 23h01 BRT (ordem de Berto: fazer o que falta)

Base: `7de9aab7a84cf13247ecce68dc1d93bdea382600` (master, CI #23). Gate obrigatório Linux 3.872 aprovados/10 skipped, teste real 33 aprovados, integração PostgreSQL 36 aprovados; Windows smoke aprovado, suíte complementar ainda em execução. Ruff 499 ocorrências, 380 arquivos fora de formato; mypy 376 erros em 97 arquivos. Advisory Linux: 7 E2E falhos e 19 erros de integração por classificação indevida de testes. CI #19 apresenta os mesmos 7 falhos/19 erros, sem alteração dos arquivos E2E. Não alegar sistema 100% validado.

Objetivo: pagar dívida técnica sem omitir falhas, reduzir cobertura, introduzir doubles, aumentar acesso externo ou desativar guardas. As verificações estáticas devem passar sem novas supressões. Unit, integração PostgreSQL e E2E local devem corresponder a seus marcadores reais; manter rastreabilidade dos casos externos não executáveis, explicitamente NOT_RUN (não PASS). Não publicar em canal real para obter evidência. Tarefas com escopo de escrita isolado; preservar arquivos não rastreados e dados privados. Sem novo push sem autorização específica do candidato.

| ID | Tarefa | Estado | Pronto quando |
|---|---|---|---|
| C01 | Ruff e formato (executor separado) | IN_PROGRESS | ruff check/format --check passam sem suprimir regras; revisão de diff e regressão |
| C02 | Mypy: corrigir contratos e narrowing reais por lote | VERIFY | zero erros sem ignores amplos e testes de comportamento; pesquisa independente realizada |
| C03 | Classificadores pytest e ambientes de teste | IN_PROGRESS | seleção por caminho/marker verificada e sem conexão indevida; todo teste PG mantém gate dedicado |
| C04 | E2E local real, diagnóstico de falhas sem mocks | IN_PROGRESS | contratos locais exercitados com processos/storage reais; SEO não vaza diagnósticos; guardas preservadas; externos rastreados NOT_RUN sem credenciais |
| C05 | CI obrigatório e convergência independente | BACKLOG | executar sobre candidato exato; zero falhas obrigatórias, dívida residual transparente; sem converter falha em advisory |

Hermes CLI não encontrado no WSL; quadro portátil conforme spec. Pesquisa independente achou marcas pytest globais incorretas e mistura de evidência interna na narrativa utilizada para descrição. A auditoria de mídia e a revisão do compilado Everon permanecem separadas e sem publicação.

## Convergência C04 — substituição explícita dos nove E2E simulados

Autorização específica: retirar os módulos históricos inválidos que não
exercitavam o contrato de publicação atual, preservando-os no Git 7de9aab e
rastreando cada um dos nove cenários em docs/publication-contract-evidence.md.
Resultado real anterior 7 failed / 2 PASS vacuosos; não mascarar a ausência de
aceitação externa. Todas as provas locais de substituição permanecem
obrigatórias no gate real sem conftest, auditadas por node ID e presença no
workflow. A aceitação remota é individual/manual, somente canal de
laboratório e com autorização específica, sempre NOT_RUN sem evidência.
Não tocar em mídia, credenciais ou conta de produção. Fixtures legadas
compartilhadas entre unit regressions foram apenas movidas para tests/fakes,
sem novos doubles. Estado C04: VERIFY até o teste focal/classificação final.
