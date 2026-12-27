# Spec N2 — Evidências factuais da preparação de live

Base: 8d76885. Escopo: G11 (referências comparáveis) e G12 (contexto atual).
A preparação permanece local; não autoriza publicação, retarget, escrita remota
ou alteração de sessão previamente preparada.

## Requisitos e critérios de aceite

| RF | Requisito / evidência |
|---|---|
| G11-R1 | Uma transmissão concluída requer intervalo real de início/fim, timestamps válidos, ordenados e não futuros, canal próprio e visibilidade pública. Não deduzir conclusão só por título, duração ou marcador de live. |
| G11-R2 | Evidência explícita inválida, incompleta, ativa/futura ou rejeitada não vira referência por fallback. Tombstones preservam rejeição; inventário histórico datado somente supre ausência de evidência legada, com origem e limite declarados. |
| G11-R3 | Comparações preservam identidade e amostra disponível; a consulta operacional possui limite de 25 itens recentes, não constitui auditoria completa do canal. |
| G12-R1 | Cenário de hoje com mapa, missão/objetivo/campanha ou modo explicitamente pendentes não afirma fatos antigos destes campos. Preservar fatos atuais independentes e histórico claramente rotulado. |
| G12-R2 | Confirmação explícita estruturada do dono prevalece; conjunções e negações são locais a predicados independentes. Texto que identifica mapa divergente não autoriza herdar o antigo: mantém campo pendente até confirmação. Sem evidência contrária, manter continuidade prevista. |
| G12-R3 | Persistir notas de incerteza fora das afirmações editoriais; sessão anterior byte a byte preservada. Caso de entrada real daily em storage temporário, pesquisa local incompleta sem credenciais, sem mocks novos. |
| GATE | Testes G11 coletados na suíte unitária, G12 no gate real-local --noconftest e auditados na classificação. Sem omitir falhas, alterar cobertura ou introduzir exceções. |

## Limites

Gramática portuguesa deliberadamente finita (não é interpretação livre de toda
narrativa); sem inferir mapas/modos arbitrários. O mapeamento de
liveStreamingDetails malformado no nível superior e o limite de amostra
permanecem riscos P2 documentados. A integração real remota, incluindo pesquisa
completa pela API/CLI autenticada, não foi testada nesta entrega.
