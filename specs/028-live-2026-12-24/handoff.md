# Handoff — spec 028 (live de 24/12 de madrugada, Everon Parte 4, N1)

## Spec (N1)

Objetivo: pacote da live pronto para `live ativa`, com capa anexada. Por quê: ordem do dono ("use a skill cerebro e
herme prepare a live de hoje"). Pronto quando: sessão `2026-12-24-1` com capa `valid: true` e `iniciar --so-checar`
7 de 7. Restrições: nenhuma escrita no YouTube; sem vidIQ; sem commit; Hermes só lê.

## Decisões do dono (24/12 ~00h50)

- Live nesta madrugada; continua Everon, Parte 4.
- Título: "Madrugada em Everon: o hardcore deixa a gente avançar? (Parte 4) | Arma Reforger PS5 AO VIVO".
- Capa pelo app do Gemini, letreiro "MADRUGADA".

## Feito

- `preparar a live` → sessão `2026-12-24-1`, `PREPARED`, pesquisa `COMPLETA`, `title_source: owner`, 33 tags
  (497/500), 15 hashtags, site, Instagram e Discord na descrição.
- Prompt da capa em `prompt-capa-gemini.md`; cópia e capa de ontem em `%USERPROFILE%\Downloads\`.
- Hermes (só leitura, `hermes-parecer.md`): "pode ir ao ar". `git status` não mostrou mudança fora desta pasta.

## Parecer do Hermes: o que foi aplicado

- Aplicado: luz do sinalizador no capacete e no colete (o prompt pedia rosto iluminado e coberto ao mesmo tempo);
  gancho da descrição trocado para não repetir a 1ª linha. Pacote refeito na mesma sessão.
- Não aplicado: trocar "pc gamer" e "videogames" (pedido do dono em 21/12); "Mapa confirmado" (linha do modelo,
  mudaria código); hashtags (15, nenhuma extra).
- Ressalva aceita de antemão: capa de noite, fora da regra "dia claro".

## Capa (rodada 2, ~01h)

- Dono mandou a imagem pelo chat; salva em `storage/live_sessions/2026-12-24-1/thumbnail-gemini.webp`.
- Conferência: jogo certo, GPNVG-18 de 4 tubos abaixado e nivelado, fuzil reto, rosto coberto, letreiro
  "MADRUGADA", marca pequena, sem selo, sem sangue. Desvio conhecido: noite (regra pede dia claro). APROVADA.
- `anexar thumbnail --confirm-art` → `valid: true`, `attested: true`, 1280×720.
- `iniciar --so-checar` → 7 de 7 OK.

## Pendente

- `live ativa --session-id 2026-12-24-1` só com a frase do dono, com o PS5 transmitindo.
- Depois da live: `live finalizada` só com ordem, com `--session-id 2026-12-24-1` e `--live-id`.
- O pacote para a outra máquina (spec 027) não tem esta sessão.

## Prompt de retomada

"Retome specs/028-live-2026-12-24/handoff.md: sessão 2026-12-24-1 pronta, capa anexada, conferência 7 de 7; falta
a frase do dono para live ativa."
