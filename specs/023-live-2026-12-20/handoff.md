# Handoff — Spec 023 (live de 2026-12-20, Everon no inverno, hardcore, N1)

Data: 2026-12-20 ~20h15 BRT · Live prevista: 21h30 · Estado: **READY_FOR_REVIEW** (nada escrito no YouTube).

## Spec (N1)
Objetivo: pacote da live de hoje pronto para `iniciar`/`live ativa` · Por quê: ordem do dono por voz ("prepare essa live", Discord/site/Instagram na descrição, tags de PVP e de outros simuladores, capa no padrão de ontem com soldado ultra equipado) · Pronto quando: sessão `2026-12-20-1` em READY_FOR_REVIEW, Discord na descrição, decisão sobre tags de Tarkov/Gray Zone, capa gerada pelo dono no Gemini, conferida e anexada · Restrições: nenhuma escrita remota; sem vidIQ; sem commit; a live de ontem (`Zg0gbLUz_wI`, sessão 2026-12-19-1) **não** recebe derivados (ordem do dono).

## Decisões do dono
- D-01: história — segunda noite da campanha de Everon que reiniciou ontem, hardcore, "bem mais difícil, muito mais complicado de avançar".
- D-02: nada de Shorts/cortes/derivados da live finalizada nesta madrugada (sessão 2026-12-19-1).
- D-03: descrição com site, Instagram e Discord do grupo (`https://discord.gg/MaEzQTxwMm`, tirado do site j4ckass.pages.dev).
- D-04: tags podem levar PVP e outros simuladores (Squad, Escape from Tarkov, Gray Zone Warfare).

## Feito
- `THUMBNAIL_IMAGE_PROVIDERS=none daily 'preparar a live' --map Everon --mode pve --server '[BR] J4CKASS MISSIONS [PVE][CROSSPLAY]' --title '<abaixo>' --cenario '<…>' --hook '<…>' --detail '<convite do Discord>'`
  → `READY_FOR_REVIEW`, `research_status: COMPLETA`, `title_source: owner`, capa `FALLBACK_PROMPT`.
- Título (escolhido por mim, 93 bytes): "Everon ficou bem mais difícil no hardcore: hoje a gente avança? | Arma Reforger PS5 AO VIVO".
- Descrição 4.214 bytes, Discord no 2º parágrafo de SOBRE ESTA LIVE (com Squad, Tarkov e Gray Zone citados).
- Tags: 27, custo 498/500 (fórmula do projeto). `squad` e `arma reforger pvp` entraram; Tarkov e Gray Zone **não cabem** sem mudar o perfil.
- Prompt da capa para o Gemini: `specs/023-live-2026-12-20/prompt-capa-gemini.md` (anexar a capa de ontem `storage/live_sessions/2026-12-19-1/thumbnail-gemini.jpg` como referência). Letreiro "DÁ PRA AVANÇAR?".
- Hermes disparado (só leitura) para parecer; saída no scratchpad da sessão (`hermes-parecer.txt`).

## Rodada 2 (ordem do dono "Pode, abre espaço", ~20h30)
- D-05: Tarkov e Gray Zone entram nas tags; o nome do servidor sai das tags e fica só no texto do cenário.
- O perfil ativo é `config/channel.yaml` (não versionado), não `config/channels/berto-rcsb-plays.yaml`. Os dois foram alterados igual:
  `tags_core` + `escape from tarkov`, `gray zone warfare`, `tarkov`; `j4ckass` saiu de `live_tag_terms_requiring_context`
  (sem `--server`, as tags `j4ckass` e `servidor j4ckass` sumiam).
- O servidor fica guardado no contexto da sessão: para tirá-lo, `--server ''`.
- Pacote ativo: `packages/live-a9f5dea7….json` — 30 tags, custo 498/500, com `escape from tarkov`, `gray zone warfare`, `tarkov`,
  `squad`, `arma reforger pvp`, `gameplay hardcore`, `j4ckass`, `servidor j4ckass`. Descrição 4.286 bytes com site, Instagram e Discord.
- Hermes (só leitura; `git status` só mostra a pasta desta spec como nova): título repete o molde das lives de 13 a 17/12;
  sugere letreiro "BEM MAIS DIFÍCIL" (afirmação) em vez de "DÁ PRA AVANÇAR?" (pergunta, como 19/12); avisa o risco de
  tag de jogo que o vídeo não mostra (mitigado pelo parágrafo do Discord que cita os jogos).
- D-06: letreiro escolhido pelo dono: "DÁ PRA AVANÇAR?" (o prompt já estava com ele).

## Capa (rodada 3, ~21h55)
- O dono colou a capa do Gemini no chat (WebP 1344×756); copiada para `storage/live_sessions/2026-12-20-1/thumbnail-gemini.webp`.
- Conferência (`conferencia-de-capa`): jogo certo ✓; GPNVG-18 com 4 tubos, rebatido para cima, nivelado ✓; fuzil reto, coronha alinhada ✓;
  rosto coberto (balaclava + lente escura) ✓; letreiro exato "DÁ PRA AVANÇAR?" no topo, branco com contorno ✓; marca PS5 | ARMA REFORGER
  no canto ✓; sem selo, sem sangue ✓; dia nublado ✓. Desvio menor: bandeira do Brasil nos dois ombros. **APROVADA.**
- `daily 'anexar thumbnail' --session-id 2026-12-20-1 --thumbnail …webp --confirm-art` → `valid: true`, `issues: []`, `attested: true`,
  JPEG 1280×720 (`thumbnail-gemini-1280x720.jpg`, sha256 `6583b365…`).
- `daily 'iniciar' --so-checar --session-id 2026-12-20-1` → 7 itens OK (sessão, data, pacote, capa, disco, leitor de cenas, IA de texto).

## Pendente
- `iniciar` (ou `live ativa`) com `--session-id 2026-12-20-1` **só com a frase do dono**, com a OBS já transmitindo.
- Ao fim: `finalizar` só com a frase do dono, em segundo plano, com `--session-id` e `--live-id`.
- Refazer `preparar a live` com título/cenário diferentes apaga o pacote e solta a capa.

## Prompt de retomada
"Retome specs/023-live-2026-12-20/handoff.md: sessão 2026-12-20-1 pronta; pacote e capa prontos, conferência OK; falta a frase do dono (iniciar)."
