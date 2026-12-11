---
name: pacote-da-live
description: Use ao preparar ou revisar título, descrição, tags, hashtags e capa de uma live (preparar a live, cenário de hoje) contra o que funciona no nicho. Dá checklist e exemplos reais; só revisão local, nunca escreve no YouTube.
---

# Pacote da live

Revise o que `<py> daily 'preparar a live' --cenario '...'` gerou na sessão antes de a pessoa dizer `live ativa`.
Esta skill só lê e sugere. Quem escreve no YouTube é a CLI, com a frase do dono (`AGENTS.md`).
Base: `specs/018-estudo-o-que-funciona/estudo.md`, `storage/market/estudo-hermes-2026-12-11.md`.

## Realidade antes de polir
- Live quase nunca vira outlier (Arma BR 6 de 77); só dispara com lançamento ou evento.
- Nossas lives já estão acima das de Arma BR: mediana 74 views contra 43. Mantém comunidade; o alcance vem do corte longo.
- Não gaste energia achando que o título da live vira viral; faça o pacote limpo e consistente.

## Título
1. Papel + risco + lugar, não descrição da partida:
   "Um sniper sozinho segurou a fronteira do Texas" (candidato `mercado:titulo_historia_papel`).
   Evite o que fazemos hoje: "Combate na fronteira do Texas: 24 min de tiros e explosões" (cita minutos).
2. Se houver sniper ou luneta no cenário, o papel vai no título (`mercado:titulo_papel_sniper`; "A Lone Sniper is Very Dangerous" 17×).
3. Série numerada ("PARTE 3", "#01") só para evento ou jogo novo (`mercado:live_serie_numerada`, ex.: GTA 6).
   Arma comum não leva número.
4. Pergunta, emoji e caixa alta não separaram outlier no Arma (< 12 pontos); não force.
5. GT7: lista ou comparação com número ("Top 5…", "X vs Y"; `mercado:gt7_titulo_lista`).
6. Título e capa dizem a mesma coisa (mesmo papel e lugar).

## Descrição
- 1ª linha com a história e o lugar (aparece antes do "mais"); depois o cenário real da live,
  horário e canal. Nada que o vídeo não mostre. Sem links inventados.

## Tags e hashtags
- Hashtags em minúsculas, do nicho e do jogo (ex.: #armareforger, #ps5); poucas, no fim.
- Tags com o jogo, o papel (sniper) e o mapa/cenário; sem tag fora do assunto.
- Tags e hashtags de referência: `storage/market/analysis-titles-AAAA-MM-DD.json` e `vidiq_competitors.json`; confira o que existe lá antes de citar.

## Capa
Passe pela skill `conferencia-de-capa` (dia, um assunto, 1 a 3 palavras, sem selo, GPNVG-18 intocado).
Chame a capa de "candidata": `mercado:capa_dia_um_assunto` é padrão a testar, não regra. O dono decide
se a capa da live segue o estilo novo ou o aprovado. Anexe a capa antes de `live ativa`.

## Saída
Mostre ao dono: título (e 1 alternativa), descrição curta, hashtags, veredito da capa, e o que é
hipótese. Registre apenas o que o dono aprovar. O que foi aplicado vira experimento
(skill `aprendizado-experimentos`).

## Lições do Hermes
- No Arma, o tema e o papel separam outliers, não a forma do título.
- Padrão de mercado só vira base após 3 promoções no nosso canal.
