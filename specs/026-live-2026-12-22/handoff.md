# Handoff — spec 026 (live de 22/12, ~23h BRT)

Spec (N1): preparar a live de hoje com os parâmetros de ontem (spec 024). Nada escrito no YouTube.

## Feito
- Sessão `2026-12-22-3` PREPARED, pesquisa COMPLETA. Título "Quarta noite em Everon: quem segura a linha quando o
  tiro começar? | Arma Reforger PS5 AO VIVO". 33 tags (497/500), site, Instagram e Discord na descrição.
- "Quarta noite" é suposição (sequência da campanha); o dono não contou o cenário de hoje.
- Prompt da capa em `prompt-capa-gemini.md` (letreiro "QUARTA NOITE").

## Pendente
- Capa: dono gera no Gemini (ou reusa a de ontem); conferir e `anexar thumbnail --session-id 2026-12-22-3`.
- `live ativa`/`iniciar` só com a frase do dono, com a OBS no ar.
- `live finalizada` da parte 2 de 21/12 (`2026-12-22-2`, `wASjw5O2hfw`) parou quando a sessão do agente fechou:
  vídeo baixado, nada publicado. Retomar só com ordem do dono, com `--session-id` e `--live-id`.
- Reel de `vRIWCOEDVxM` (22/12 19h) ficou REJECTED; reenviar só com `publicar nas redes`.

## Rodada 2 (~23h): hoje é a parte 2
- Ordem do dono: capa de ontem com "parte 2" pequeno. Capa em `capa-parte-2.jpg` (texto local com PIL).
- Pacote refeito na sessão `2026-12-22-3`: "Terceira noite em Everon: agora a gente consegue passar? (Parte 2) |
  Arma Reforger PS5 AO VIVO". "Quarta noite" descartado; `prompt-capa-gemini.md` não será usado.
- Capa anexada; `iniciar --so-checar` sem bloqueio. Falta só `live ativa` com a OBS no ar.
- A capa mantém os desvios de ontem (óculos levantado, céu escuro); escolha do dono.

## Rodada 3 (23/12 ~00h20): parte 3
- `live ativa` aplicou a parte 2 em `SxhdTbEgWfw` (VERIFIED). A conexão caiu; a live encerrou com 72 min.
- `2026-12-22-3` encerrada com `--so-encerrar` (nada publicado).
- Sessão `2026-12-23-1` PREPARED, título "(Parte 3)", capa `capa-parte-3.jpg`, `iniciar --so-checar` 7/7 OK.
- Sem derivados ainda: `2026-12-22-2` (`wASjw5O2hfw`) e `2026-12-22-3` (`SxhdTbEgWfw`), além da parte 3.
  `live finalizada` só com ordem do dono, com `--session-id` e `--live-id`.

## Rodada 4: dono pediu para tirar "Terceira noite"
- Capa `capa-de-volta.jpg` ("DE VOLTA" + "PARTE 3"): letreiro antigo apagado localmente (PIL/numpy), capacete e
  GPNVG-18 intactos. Título "De volta a Everon: ... (Parte 3)"; descrição atualizada. Escolha do texto foi do agente.

- Capa final: `capa-surreal.jpg` ("SURREAL" + "O COMBATE" pequeno), pedido do dono; substitui "DE VOLTA". Título mantido.

- Capa definitiva: `capa-surreal-gemini.webp` (Gemini, enviada pelo dono), anexada em `2026-12-23-1`.
- `live ativa` aplicou a parte 3 em `wlrtNq1qjnM` (VERIFIED).
- 23/12 ~10h50: `live finalizada` da parte 3 concluída (CLEANED). Short `lGXNzDQVjQQ` agendado 27/12 12h; sem gameplay.
  Falta no Studio: vídeo relacionado. Título automático ("Isso esquentou rápido") a revisar com o dono.
  Parte 2 de 23/12 (`2026-12-22-3`, `SxhdTbEgWfw`) e de 22/12 (`2026-12-22-2`) sem derivados.
- 23/12 ~12h: título do `lGXNzDQVjQQ` trocado para "Mandei o foguete de dentro do quintal" (texto em
  `texto-short-lGXNzDQVjQQ.json`); descrição sem o texto técnico, com links e hashtags. Agendamento 27/12 12h mantido.

- 23/12: commits `69258de`, `5f45a6c`, `1443658` enviados (push pedido pelo dono) após 3546 testes em cópia limpa. Fora do commit: perfil versionado (quebra um teste de tags), specs das lives, `_store_credential_set.py`.

- 23/12 ~16h: corrigidos os 2 apontamentos do Codex no PR 2 (links em 1º parágrafo gigante; nova tentativa de Reel:
  só Instagram, 3 vezes em 6 h, só itens com `released_at`). 3548 testes ok; a 1 falha é do perfil versionado não
  commitado. Falta commit, push e PR (só com ordem do dono). PR 2 já mesclado (`923989e`).
- 23/12: limite de reenvio também para Shorts do inventário (3º apontamento do Codex); 3549 testes ok. Falta commit e PR.
- 23/12 ~20h30: PRs 3 e 4 mesclados; `master` igual à `feat/thumbnail-studio`.
