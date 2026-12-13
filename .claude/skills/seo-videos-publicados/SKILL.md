---
name: seo-videos-publicados
description: SEO dos vídeos já publicados por dados (spec 017) — escolhe os piores da coorte, prepara título, descrição, capítulos e tags a partir do conteúdo real e aplica só com ordem do dono ou ordem permanente. Use para "otimizar vídeos antigos", "melhorar SEO do canal" ou ao ler o relatório diário.
---

# SEO dos vídeos publicados

Siga também `.skills/youtube-max-optimizer/SKILL.md` (todo vídeo é um caso novo; nada só pelos metadados).

| Ordem | Escreve no canal? |
|---|---|
| `<py> daily 'preparar otimização do vídeo <id>'` | Não: analisa o conteúdo real, pesquisa e grava o pacote `READY_FOR_REVIEW` + `latest.json` |
| `<py> daily 'aplicar otimização do vídeo <id>'` | **Sim**: só o pacote preparado e conferido por hash; snapshot, leitura de volta e desfazer |
| `<py> daily 'otimizar o vídeo <id>'` | **Sim**: prepara e aplica de uma vez (ordem antiga) |

- **Quem otimizar:** `src/domain/services/cohort_ranking.py` (pior posição na coorte do mesmo formato e idade; vídeo com ≥ 7 dias, fora do descanso de 28 dias, fora de teste do Studio).
- **Como:** dicas de `market_hints()` (mercado) + padrões base de `learned_patterns.yaml`; título com curiosidade e voz de quem jogou (ver memórias de títulos/hashtags).
- **Limites:** 1 troca de título por vídeo; 3 vídeos por dia na ordem permanente. Cada aplicação vira experimento.
