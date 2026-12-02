# Contrato da CLI diária: mudanças da spec 002

| Ordem ou opção | Antes | Depois |
|---|---|---|
| `daily 'o cenário de hoje é <texto>'` | — | Grava `context.scenario` na sessão aberta e não faz escrita remota. |
| `--cenario "<texto>"` | — | Aceita em `preparar a live`, com o mesmo efeito. |
| `--trecho HH:MM:SS-HH:MM:SS` (repetível) | — | Aceita em `live finalizada` e `preparar os shorts`. Um trecho inválido, com fim ≤ início ou fora da duração, bloqueia antes de baixar ou renderizar. |
| `otimizar o vídeo` / `otimização máxima do vídeo` | só metadados, thumbnail nunca alterada | Metadados + thumbnail nova, com readback. Se a arte falhar: thumbnail atual mantida e prompt na saída. |
| Saída de `preparar a live` | só JSON | Com `research_status=INCOMPLETA`, imprime um aviso em stderr antes do JSON: `⚠ PESQUISA INCOMPLETA: <mensagem>`. |
| Saída de `live finalizada` | JSON | O JSON lista, por item, `moment_source`, `publish_at`, `status`, `short_cover.applied` e o caminho `social/`. |

As ordens autorizadoras não mudam. `--trecho`, `--cenario` e `o cenário de hoje é` não autorizam escrita.
