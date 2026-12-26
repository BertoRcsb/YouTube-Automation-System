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
