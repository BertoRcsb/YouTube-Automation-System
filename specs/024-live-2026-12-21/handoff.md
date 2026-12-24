# Handoff — spec 024 (21/12, ~22h50 BRT)

## Feito
- `config/channel.yaml` (não versionado): `tags_core` com 30 termos em ordem de prioridade; `#jogosdeguerra` em
  `hashtags_market`. O perfil versionado não tem `tags_core` e não foi mexido.
- `preparar a live` → sessão `2026-12-21-1`, PREPARED. 33 tags, custo 497/500; descrição 4573 bytes com site,
  Instagram, Discord e parágrafo dos jogos de referência; 15 hashtags. `servidor j4ckass` não coube.
- Prompt da capa: `prompt-capa-gemini.md` (anexar a capa de 20/12 como referência). Letreiro "TERCEIRA NOITE".
- Hermes (só leitura): risco de "metadados enganosos" nas tags/descrição com outros jogos; sugeriu título mais curto
  "… o inverno hardcore perdoa? …". Nada alterado: os jogos foram pedido do dono.

## Pendente
- Dono gera a capa no Gemini; conferir (`conferencia-de-capa`) e `anexar thumbnail`; depois `iniciar --so-checar`.
- `iniciar`/`live ativa` só com a frase do dono.
- Código não commitado e sem testes: `--titulo-short` junto de `--gameplay` (`daily_media.py`, `daily_commands.py`).
- Redes: Shorts da sessão `2026-12-20-1` vão para `publicar nas redes` conforme ficarem públicos (22/12 a 25/12, 12h).
- 2 Reels antigos sem arquivo (`lFPVldVlrsA`, `lJHL3fUj-74`).

## Retomada
"Retome specs/024-live-2026-12-21/handoff.md."

## Rodada 2 (ordem por voz: "usar as skills do Hermes e o cérebro")
- Hermes rodou só leitura com `pacote-da-live`, `mercado-que-funciona`, `conferencia-de-capa`, `texto-natural`
  (saída em `storage/logs/hermes_2026-12-21.md`; `git status` igual antes e depois). `--skills` não aceita skill de
  projeto (`unknown_skill`): pedir no texto do `-z`.
- Aplicado: prompt da capa com GPNVG-18 ABAIXADO (regra `nvg.posicao: abaixado`), soldado em um terço, menos
  elementos; 1ª linha da descrição com a história (`--primeira-linha`). Pacote refeito na mesma sessão, 497/500.
- Não aplicado (contraria ordem do dono): tirar PvP, Tarkov, Gray Zone, pc gamer, videogames; tirar `#arma4`.
- Em aberto: letreiro "TERCEIRA NOITE" (atual) ou "INVERNO HARDCORE" (sugestão do Hermes, casa com a cena de dia).

## Capa
- Capa do Gemini colada no chat, anexada em `2026-12-21-1` (`valid: true`, `attested: true`); `iniciar --so-checar` 7/7 OK.
- Desvios da `conferencia-de-capa`: GPNVG-18 levantado (regra: abaixado; igual à capa de 20/12) e céu escuro
  (regra: dia claro). Letreiro, fuzil, 4 tubos, marca e bandeira OK. Anexada porque o dono a enviou.
- Falta só `iniciar` com a frase do dono, com a OBS no ar.

## Pós-live (22/12)
- Lives: parte 1 `SuBkS7T7Oa8` (53 min), trecho curto `LDGUsxPX2WA` (2 min), parte 2 `wASjw5O2hfw` (16 min).
- Ordem do dono: "hoje é somente 1 short e 1 reel". Short da parte 1 `kb-jMSwQh3E` agendado para 26/12 12h
  (fila de um por dia). Parte 2 (`2026-12-22-2`) não foi finalizada: download parcial, sem derivados.
- Reel: `qw_0UAfwabQ` publicado 22/12 ~12h10 (https://www.instagram.com/reel/DhQVg_-hyf2/). Ele não saiu em 21/12
  porque nada roda `publicar nas redes` depois do horário agendado (serviço `social-scheduler` parado).
- `vRIWCOEDVxM` e `kb-jMSwQh3E` ainda sem Reel.
