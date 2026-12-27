---
name: pacote-da-live
description: Use ao preparar ou revisar título, descrição, tags, hashtags e capa de uma live (preparar a live, cenário de hoje) contra o que funciona no nicho. Dá checklist e exemplos reais; só revisão local, nunca escreve no YouTube.
---

# Pacote da live

Revise o que `<py> daily 'preparar a live' --cenario '...'` gerou na sessão antes de a pessoa dizer `live ativa`.
Esta skill só lê e sugere. Quem escreve no YouTube é a CLI, com a frase do dono (`AGENTS.md`).
Base: `specs/018-estudo-o-que-funciona/estudo.md`, `storage/market/estudo-hermes-2026-12-11.md`. Para Berto, comparar os handoffs aprovados das specs 023, 024, 026 e 028 e a regra operacional em `AGENTS.md`; a ordem mais recente é preservar o SEO amplo, inclusive sem vidIQ.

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
- Hashtags pertinentes em minúsculas, do nicho e do jogo, ao final (até 15 como limite editorial, não técnico).
- Tags: preserve o núcleo aprovado factual e amplo de games, gameplay, FPS/tiro, guerra, milsim, comunidade gamer e público PvP/PvE. Baseline 30–33 tags / 497–498 de custo nas specs anteriores; não force contagem, mas preencha 490–500 quando houver termos úteis, calculando custo real e diversidade, nunca excedendo 500. Jogos vizinhos são afinidade de público, não conteúdo do vídeo: não induzir a erro; relação natural na descrição, sem copiar tags alheias.
- Tags e hashtags de referência: `storage/market/analysis-titles-AAAA-MM-DD.json` e `vidiq_competitors.json`; confira existência e data antes de citar. Sem consulta/pesquisa disponível, preserve o núcleo aprovado; marque a cobertura incompleta, não reduza a lista nem invente volume. vidIQ é opcional, somente com ordem e saldo autorizado.

## Capa
Passe pela skill `conferencia-de-capa` (dia, um assunto, 1 a 3 palavras, sem selo, GPNVG-18 intocado).
Chame a capa de "candidata": `mercado:capa_dia_um_assunto` é padrão a testar, não regra. O dono decide
se a capa da live segue o estilo novo ou o aprovado. Anexe a capa antes de `live ativa`.

## Saída
Mostre ao dono o pacote integral: título e primeira linha, descrição completa, tags e custo calculado, hashtags, links, comparação com as quatro referências, veredito e hash/arquivo da capa final, origem/limitações de pesquisa. Registre versão exata e aprovação; sem arquivo de capa não diga que ela está anexada. O que foi aplicado e lido de volta vira experimento (skill `aprendizado-experimentos`).

## Checklist após live ativa
Esta skill continua somente leitura/revisão. A aplicação autorizada usa CLI oficial ou fallback manual assistido pelos controles oficiais do Studio, com alvo e versão exatos. Compare e preserve edições posteriores já aprovadas. Registre snapshot e readback separado de título, descrição, tags, capa, categoria/jogo e playlist própria. Cards/telas finais ficam pendentes se a live ativa não disponibilizar o controle; reavaliar o mesmo ID após processamento bem-sucedido do replay, vinculado ao hash do recibo. Cards 0–2: zero exige motivo factual/evidência; cada vídeo/playlist deve ser próprio, por ID e tempo finito dentro da duração. Tela final: inscrição + vídeo/playlist pertinente do mesmo canal com ID e evidência, janela 5–20s dentro dos últimos 20s de vídeo >=25s. Evidência de processamento alterada, falha ou pendência invalida a revisão. Só marcar VERIFIED após salvar, reabrir e conferir o campo. `STUDIO_ASSISTED_PENDING` distingue API verificada de Studio pendente; reavaliar com `daily 'status da live' --session-id <id>` e registrar apenas recibo real com `--studio-receipt <arquivo.json>` (spec 031). `STUDIO_ASSISTED_READBACK_RECORDED` registra recibos manuais dessas operações; não comprova UI autenticada ou finalização remota por si só. Se não houver acesso, evidência ou autorização, registrar motivo/próxima ação e não declarar conclusão. Sem trim do original, publicação implícita ou outra operação fora da ordem.

## Lições do Hermes
- No Arma, o tema e o papel separam outliers, não a forma do título.
- Padrão de mercado só vira base após 3 promoções no nosso canal.

Se Edge/Studio, WSL ou API falhar, siga `docs/RECUPERACAO-SESSAO-YOUTUBE.md` e `auth-doctor` antes de pedir novo login; timeout não prova sessão expirada.
