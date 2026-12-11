---
name: analise-de-dados-do-canal
description: Use para ler os ledgers de storage/learning e o mercado e responder "como está o canal?", "o que funcionou?" ou "esse vídeo é outlier?". Ensina coorte, outlier pela mediana, sinal fraco e quais arquivos abrir. Só leitura.
---

# Análise de dados do canal (só leitura)

Nunca escreva em `storage/`; nunca chame YouTube, Instagram ou vidIQ. Rode `<py> daily 'medir o canal'`
(só leitura) para atualizar, se pedirem. Todo número vem de arquivo; ausente continua ausente (nunca vira zero).

## Os ledgers (`storage/learning/*.json`)
Formato: `{"<chave>": {"observations": [{dimensions, evidence_id, observed_at, source, value}]}}`.
Chave = `<video_id>:<métrica>`.
- `video_performance.json`: longos. Métricas `views`, `avg_view_duration_s`, `avg_view_pct`, `subs_gained`, `watch_time_min`.
  `dimensions.age_days` é a idade da coorte (2, 7, 28) e traz `published_at`.
- `shorts_performance.json`: mesmas métricas, `format: short`.
- `live_performance.json`: lives; `analytics_status: UNAVAILABLE` com `value: null` = sem Analytics, não é zero.
- `seo_packaging.json`: `<id>:views` (com `title` nas dimensões), `<id>:experiment:N` (antes/depois da troca:
  `baseline`, `control_before`, `kind`, `pattern_id`, `status: OPEN`) e `daily:*` (publicações verificadas).
- `channel_performance.json`: `<UC...>:weekly_views`, `weekly_watch_time_min`, `weekly_subs_gained/lost`,
  `live_history_avg_views/likes`. Chaves `reach:<video_id>:impressions` e `:ctr` (código `learning/reach.py`)
  hoje NÃO existem nos arquivos (0 ocorrências): a Reporting API está desativada. Sem CTR, fale só em views.
- `market_benchmarks.json`: views/likes de referências do nicho. `live_thumbnails.json`: capas já usadas.

## Coorte
Coorte = formato (longo, Short, live) + idade (2, 7 ou 28 dias). Só compare vídeos da mesma coorte.
Um vídeo é "pior da coorte" pela posição (`src/domain/services/cohort_ranking.py`); vira candidato de SEO
só com 7 dias ou mais, fora dos 28 dias de descanso e fora de "Testar e comparar".

## Outlier
`ratio = views ÷ mediana do próprio canal`, mesmo formato, vídeo com 3 dias ou mais, canal com pelo menos 5 vídeos.
Outlier = ratio ≥ 2 (`storage/market/channels.json`, `study-2026-12-11.json`). Não use views/hora (favorece vídeo novo).
Exemplo: "Lone Sniper" 17× (978 mil); nosso longo noturno 22,7× (476 views).

## Sinal fraco (diga isso)
- Menos de 5 outliers (lives de Arma BR: 6 de 77, quase todas GTA 6; GT7 live: 5).
- Nosso longo 5 outliers × 6 demais; baseline de 1 a 4 views; coleta parcial (89 de 284 janelas gravadas).
- Horário e duração (confiança baixa); GT7 BR tem só 3 canais.
- Alta do canal inteiro (3.812 views contra 2.069) não é crédito de uma troca: o canal é o controle.
- Traço de título de outro grupo: veja o tema antes (Shorts "GT7 BR" eram GTA 6).

## Perguntas e arquivos
- Como está o canal? `channel_performance.json` + `storage/improvement/weekly/AAAA-MM-DD.md`.
- Esta troca funcionou? `seo_packaging.json` (experimentos): ≥ 10% sem piora acima de 5% promove; senão observar ou desfazer.
- O que o nicho faz? `storage/market/study-*.json`, `analysis-titles-*.json`, `analysis-thumbs-*.json`, `specs/018-estudo-o-que-funciona/estudo.md`.
- O que testar? Candidatos `mercado:*` (viram base só após 3 promoções, `learned_patterns.yaml`).

## Formato da resposta
Funcionou, piorou, testar, dados insuficientes. Cada achado com confiança (alta/média/baixa) e amostra (n).

## Lições do Hermes
- Mediana dos nossos longos: 13 views contra 28.734 no Arma BR: o ganho possível está no título e na capa dos longos.
- Compare Arma e GT7 por grupo próprio.
