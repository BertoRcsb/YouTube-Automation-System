---
name: mercado-que-funciona
description: Estudo diário do que funciona nos outros canais do nicho (spec 017) — outliers por views/hora entre 10 canais BR e 10 internacionais, estrutura de títulos, tags, horários e vidIQ dentro do teto; gera padrões CANDIDATOS. Use para "estudar o mercado", "o que os outros canais estão fazendo", SEO do YouTube ou ao montar títulos e capas.
---

# O que funciona no mercado

Código: `src/application/services/market_study.py` (+ `daily_research.collect_daily_research`). Ordem: `<py> daily 'estudar o mercado'` (só leitura), também rodada dentro de `melhorar o canal`.

- **Outlier** = vídeo com views/hora ≥ 2× a mediana do mercado do dia (mínimo 5 vídeos medidos).
- Compara outliers × demais: tamanho do título, número, pergunta, "|", caixa alta, jogo no começo, tags/hashtags, duração, horário.
- Diferença grande (≥ 20 pontos) com ≥ 5 outliers vira **padrão candidato** em `learned_patterns.yaml`. Candidato **nunca** vira base sem passar pelo experimento (skill `aprendizado-experimentos`).
- vidIQ: só dentro do teto (`storage/vidiq/credits.json`: 70/dia, 2.000/mês). Sem crédito, segue sem vidIQ.
- Saída: `storage/market/AAAA-MM-DD.json` e as dicas de `market_hints()` (entram nos prompts).

Nunca copie título, texto ou arte de outro canal: o estudo extrai padrões, não conteúdo. Métrica privada de concorrente não existe aqui; o que não foi medido fica ausente.
