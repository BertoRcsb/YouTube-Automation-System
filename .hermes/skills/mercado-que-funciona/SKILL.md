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

## Desde a spec 018
- **Outlier por canal:**
  - `src/application/services/channel_outliers.py`: os últimos 50 vídeos de cada canal de `storage/market/channels.json`;
  - `ratio = views ÷ mediana do próprio canal`, no mesmo formato, com 3 dias ou mais; outlier = 2× ou mais;
  - mais forte que views/hora.
- **Grupos de canais:** Arma BR, Arma internacional, GT7 BR, GT7 internacional, PS5 BR, PS5 internacional e os concorrentes do vidIQ (`vidiq_list_competitors`, grátis). Roda para cada jogo do canal (Arma e GT7).
- **vidIQ cobrado por tool** (`CreditBudgetGuard` + `CreditLedger`), só com `VIDIQ_CREDITS=1`. Saldo 0 até 13/12/2026; a parte paga (outliers, `vidiq_title_thumbnail_wins`, nota de capa) roda depois disso, no teto de 300 créditos do estudo.
- **Achados de 2026-12-11** (`specs/018-estudo-o-que-funciona/estudo.md`):
  - live quase nunca vira outlier; o alcance vem dos vídeos longos;
  - título com história, papel e risco (sniper!) vence a descrição da partida;
  - GT7: lista ou comparação com número.

## Lições do Hermes
- Grupo com menos de 5 outliers (ex.: lives de Arma BR, 6 de 77) é sinal fraco; confira o tema antes de tirar regra, porque quase todos eram GTA 6.
- Antes de usar um traço de título de outro grupo, veja o assunto dos outliers: Shorts "GT7 BR" eram carros de GTA 6, não de GT7.
- No Arma, o que separa outlier é o tema e o papel (sniper, piloto, civis), não a forma do título (pergunta, caixa alta, emoji: diferença < 12 pontos).
- Lançamento forte (GTA 6) distorce PS5 BR inteiro; compare Arma e GT7 por grupo próprio.
- Descoberta de canais por busca traz muito ruído fora do nicho; só proponha canal depois de checar o tema.
- Duas rodadas com poucos dias de distância quase não mudam (717 × 711 outliers); só chame de "mudou" diferença ≥ 12 pontos que se repita.
- Shorts de Arma internacional são o grupo com mais outliers (104 de 417): falha engraçada, balística e comparação "X VS Y" curta; use como fonte de ideia de Short.
- Nosso canal tem mediana minúscula, então um "outlier" de 26× pode ser só 476 views; trate como sinal fraco.
- Antes de sugerir canal, procure o nome em `storage/market/channels.json`: os campeões de outlier de Arma e GT7 já estão lá.
- Simracing em volante e pedal rende milhões em Shorts de GT7 internacional; é ideia de Short, não de live.
- Traço de título que aparece numa rodada e some na seguinte (ex.: "!" em Arma BR longo, "|" em PS5 internacional) é ruído; só confie no que se repete, como número, "!" e "|" no GT7 internacional longo (41 de 256).
- A razão de um Short viral cai de uma rodada para outra (187× para 109×) porque a janela dos 50 últimos vídeos muda; compare tema, não o número exato.
- O ranking de Arma BR longo mistura outros jogos (um RTS com 273× e GTA 6 com 57×); só Operador Rigoroso (20,6×) é Arma de verdade, então olhe o tema antes de tirar lição.
- Atualização do próprio jogo (Spec IV do GT7) cresce no canal oficial em longo (28×) e Short (67×); é assunto de "o que mudou", não de formato de título.
