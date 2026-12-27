# Tarefas e gates

| ID | Dependência | Estado / verificação |
|---|---|---|
| G11.1 | contrato | Mapper, intervalo tipado, identidade e visibilidade: implementado. |
| G11.2 | G11.1 | Fallback somente quando ausência legada; tombstones de rejeição: implementado. |
| G11.3 | G11.2 | Seis arquivos focados: 102 aprovados, 1 skip legado; 29 determinísticos incluídos. Revisão independente aprovada com P2 registrados. |
| G12.1 | contrato | Merge de cenário/sessão pendente, notas e continuidade: implementado. |
| G12.2 | G12.1 | Conjunções, negação localizada, conflito textual e override estruturado: implementado. |
| G12.3 | G12.2 | 18 testes locais, CLI real sem mocks novos e sessão anterior preservada: aprovados. Revisão independente de comportamento aprovada. |
| Gate | G11.3,G12.3 | Integrar classificação e workflow real-local; execução remota CI pendente. |
| Aceitação remota | autorização separada | NOT_RUN; sem pesquisa completa autenticada, escrita, publicação ou alteração de live. |
