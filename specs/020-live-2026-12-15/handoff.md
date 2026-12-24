# Handoff — Spec 020 (live de 2026-12-15, Everon no inverno hardcore, N1)

Data: 2026-12-15 ~22:10 BRT · Estado: **preparada** (sessão `2026-12-15-1`, `READY_FOR_REVIEW`). Nenhuma escrita remota.

## Spec (N1)
Objetivo: pacote da live de hoje pronto para `live ativa` · Por quê: ordem do dono ("prepare a live de hoje") · Pronto quando: sessão em `READY_FOR_REVIEW`, pesquisa completa, capa conferida e anexada · Restrições: nenhuma escrita remota; sem vidIQ.

## Decisões do dono
- Cenário igual ao de ontem: "Everon no inverno: o esquadrão tenta tomar Everon inteira, servidor no modo hardcore".

## Feito
- `daily 'preparar a live' --cenario '<cenário>'` → sessão `2026-12-15-1`, `research_status: COMPLETA` (10 BR + 10 internacionais, 25 próprios), `term_coverage.ok: true`.
- Capa automática pelo Codex (`thumbnail-auto.jpg`, sha256 `a83b6541…`): conferida pelo checklist `conferencia-de-capa` (GPNVG-18 abaixado, 4 tubos em fileira; SR-25 reto; dia claro; só "EVERON"; marca pequena; sem selo) e anexada com `--confirm-art` (`valid: true`, 1280×720, `issues: []`).

## Pendente
- **Título** gerado é genérico: "Everon no inverno | Arma Reforger PS5 AO VIVO" (`own_shapes`). Se o dono escolher outro: `DAILY_ART_AI=0 daily 'preparar a live' --session-id 2026-12-15-1 --cenario '<cenário>' --title '<título>'` e **reanexar** a capa.
- Na hora da live (OBS no ar): só com a frase do dono, `daily 'iniciar'` ou `daily 'live ativa'`.

## Prompt de retomada
"Retome specs/020-live-2026-12-15/handoff.md: sessão 2026-12-15-1 preparada com capa anexada; falta decidir o título e, com o OBS no ar, a frase iniciar/live ativa."

## Título novo (ordem do dono "Usar o título novo", 2026-12-15 ~22:15)
- `DAILY_ART_AI=0 preparar a live --session-id 2026-12-15-1 --title 'Everon congelado: será que o esquadrão aguenta o hardcore? | Arma Reforger PS5 AO VIVO'` → `READY_FOR_REVIEW`, `title_source: owner`, `title_gate: true`, termos ok, 1ª linha da descrição = título.
- Capa `thumbnail-auto.jpg` reanexada (`valid: true`).
- `iniciar --so-checar`: tudo OK (pacote, capa, disco, leitor de cenas, IA de texto).
- Pendente: só a frase do dono `iniciar` ou `live ativa` com o OBS no ar.

## Capa variada "COMBATE URBANO" (ordens do dono, 2026-12-15 ~22:20)
- Pedidos: "Retire o everon e coloque combate urbano" e "mude um pouco essa thumb, está ficando igual todos os dias, tenha uma variação dela".
- A 1ª tentativa (mesma composição, só o letreiro) foi interrompida antes de gerar, porque o dono pediu variação.
- Nova geração pelo Codex só com a folha `sheet.png` como referência (uso do dia: 4). O prompt é o da capa automática com composição e cena trocadas: câmera baixa, soldado agachado no terço direito junto à quina de um prédio, rua estreita de Everon com carro em chamas, colegas numa porta, blindado na fumaça, letreiro em duas linhas à esquerda. Travas do óculos, do fuzil e do dia mantidas. Prompt em `thumbnail-prompt-combate-urbano.md`, script em `gerar-capa-combate-urbano.py`.
- Checklist `conferencia-de-capa` ok. **Capa anexada:** `thumbnail-combate-urbano-1.png` (sha256 `f17d0e57…`, `valid: true`, 1280×720).
- `iniciar --so-checar`: tudo OK. Título não mudou (cita "hardcore", não Everon na capa).
- Se o dono quiser essa variação sempre, isso é mudança no `thumbnail_universe.yaml` e pede spec e OK.
- Pendente: só a frase do dono `iniciar` ou `live ativa` com o OBS no ar.

## live ativa (ordem do dono, 2026-12-15)
- `daily 'live ativa' --session-id 2026-12-15-1` → **VERIFIED**: live `emPs3easgXM`, `metadata_readback_matches: true`, `thumbnail_readback_matches: true`, `thumbnail_policy: custom`, sessão `LIVE_ACTIVE`.
- Leitura direta (`inspect-video`): título novo e descrição do pacote.
- Próximo: ao fim da live, só com a frase do dono, `daily 'live finalizada' --session-id 2026-12-15-1 --live-id emPs3easgXM` (ou `finalizar`) em segundo plano, timeout ≥ 9000 s (leva 1 h+).

## live finalizada (ordem do dono, 2026-12-16 madrugada)
- Dono: "live finalizada. Essa live teve muito conteúdo bom".
- Rodando em segundo plano: `timeout 14400 daily 'live finalizada' --session-id 2026-12-15-1 --live-id emPs3easgXM`, log em `/tmp/claude-1000/-home-ronan-Projects-YouTube-Automation-System/4ab57267-66c7-4450-ad4b-4220608b1ebb/scratchpad/live_finalizada.log`.
- Depois: revisar por quadros cada Short/corte gerado antes do resumo (lição da 019: o Short automático pode ser ruim). Se o automático for fraco, procurar picos à mão (o dono disse que a live teve muito conteúdo bom).
- 1ª rodada (01:29–05:29): VOD esperou/baixou até 05:11 (9075 s, 1080p60); análise e transcrição ok (760 segmentos, 20 momentos); cortada pelo timeout (exit 124) no leitor de cenas. Nada escrito.
- 2ª rodada (mesma ordem, `timeout 14400`) iniciada ~05:52, log `live_finalizada2.log` no scratchpad.
- 2ª rodada (05:52–06:22): `PUBLICAÇÃO_PROCESSADA`. 11 capítulos (`media/chapters.txt`). **Um único Short automático** `594786c144ec877debf7` (01:55:49–01:56:04, título "Isso esquentou rápido."), enviado como **`YAcuvP4Cupw`**, agendado para **18/12 12:00 BRT** (15:00Z), capa de Short aplicada. Tarefa do Studio: vídeo relacionado → `d93vTA2nsAQ`.
- **Revisão por quadros: o Short automático é fraco** (noite, mira com laser IR parada na mata, sem inimigo, sem tiro). Não foi mexido no YouTube; mudar a agenda/visibilidade dele pede ordem do dono.
- Busca manual (pico de áudio por segundo + mosaicos + Whisper local nas janelas): 24:40 mata parada; 17:30 subida a pé; 33:55 ferido no chão se curando; 39:20 bússola/base; 51:35 mata com aliados de camisa branca ("o cara falou que é nosso amigo"), papo do Pedro com gripe; 53:05 estrada/vila; 1:03:35 base com aliados; 1:34:05 pôr do sol, mira parada. **Melhor candidato: ~1:15:58–1:16:40 (4558–4600 s): helicóptero no céu, impacto perto do farol, explosão ao lado do jogador cobrindo de neve/poeira, depois mira num bunker com fumaça.**
- Pendente (dono): dizer quais momentos lembra; decidir o que fazer com `YAcuvP4Cupw`; se aprovar um trecho, `preparar os shorts --session-id 2026-12-15-1 --reabrir --trecho <início-fim> --titulo-short '<título>'` (local) e depois `publicar --candidate-id <novo>` só com a frase do dono.

## Troca do Short fraco (ordem do dono "Trocar pelo trecho bom", 2026-12-18 ~02:10)
- Trecho conferido por quadros (4 fps): 01:16:34–01:16:50. Luneta na barraca, arma baixada, helicóptero passa soltando fumaça por cima do jogador (01:16:38) e explode perto do farol (01:16:39), coluna de fumaça até 01:16:44. Dia claro, neve. Quase sem fala no trecho. Não há prova de quem derrubou o helicóptero: o texto não afirma isso.
- `preparar os shorts --session-id 2026-12-15-1 --reabrir --trecho 01:16:34-01:16:50 --titulo-short '...'` (local, 49 min por causa do leitor de cenas) → candidato **`62e6646a94b419813046`**, 16 s, 1080×1920, 60 fps, com áudio (média −23 dB), `video_sha256 776eb4b2…`.
- `ajustar texto do short 62e6646a94b419813046` (local): título "Tirei o olho da luneta e o helicóptero já vinha caindo #armareforger #gaming #milsim #ps5"; descrição humana com cenário, CTA e link da live (`text_source: dono`).
- A mesma rodada criou dois automáticos, **não revisados e com descrição de detector**: `2aa749ecfe3ce4afc8cb` ("E agora?", 51:34–51:49) e `cdff586f2dcaabf8b97e` ("Segura essa posição!", ~1:34:05). O handoff acima já tinha achado esses dois momentos fracos. `publicar` sem `--candidate-id` publicaria os três: **sempre usar `--candidate-id`**.
- Nada foi escrito no YouTube. `YAcuvP4Cupw` continua privado com `publishAt 2026-12-18T15:00:00Z` (12:00 BRT).
- Para trocar, com a ordem do dono:
  1. `daily publicar --session-id 2026-12-15-1 --candidate-id 62e6646a94b419813046 --publish-at 2026-12-18T12:00` (horário explícito não passa pela fila de vagas; precisa ser futuro).
  2. Tirar a data de `YAcuvP4Cupw`. **A CLI não tem ordem para isso** (`set_privacy` privado→privado é no-op; o candidato já está `SCHEDULED`). Caminhos: o dono muda para "Privado" no Studio, ou uma escrita direta em `videos.update` (status privado, sem `publishAt`), com snapshot e leitura de volta, só com ordem explícita do dono.

## Vídeos privados do canal (levantamento de 2026-12-18, só leitura)
- `rYb6eyKVrLQ` e `fURoXEeuu-w` ("Film - PROJECT - 2026_12_16_22_27_3*", Share Factory do PS5, 16/12 22:57 e 17/12 00:29): `processingStatus: processing`, duração `P0D`, miniatura 404 depois de 25 h. Sem conteúdo para assistir: nenhum SEO preparado. Suposição: é a corrida 4FUN da Nitro Racing BR (spec 013) e o envio foi interrompido. O dono disse que vai subir outro vídeo.
- Privados antigos sem decisão: `id6SVlHs33U`, `QMTLs0qSTpQ`, `-W41n0GCF80` ("Corte: atividade registrada", 02/12), `MKov0a_xup0` (Short, 08/11), `VxupzH0sz14` (não listado, 05/11).
- Base de SEO de GT7 (estudo `storage/market/2026-12-17-gran_turismo_7.json`): 61% dos outliers têm número no título, 17% pergunta, média de 57 caracteres; tags gt7, gran turismo 7, racing.

## Prompt de retomada (2026-12-18)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Troca do Short fraco': o Short novo 62e6646a94b419813046 está preparado e revisado; falta a ordem do dono para publicar às 12:00 de 18/12 e tirar YAcuvP4Cupw da agenda. Depois, quando o vídeo da corrida terminar de processar, preparar a otimização dele."

## Troca feita (ordem do dono "Publicar e trocar", 2026-12-18 ~08:31–08:34 BRT)
- `daily publicar --session-id 2026-12-15-1 --candidate-id 62e6646a94b419813046 --publish-at 2026-12-18T12:00`, ordem `2026-12-15-1-daily-878e91016cd4`. Precisou de três rodadas da mesma ordem, sem reenviar o arquivo:
  1. envio ok → vídeo **`3O1Ft3PMZpI`**; metadados `REMOTE_METADATA_MISMATCH` (a leitura de volta não bateu em ~3 s e o gateway desfez a escrita, deixando só a tag de staging);
  2. metadados aplicados e agendamento escrito; a leitura do agendamento atrasou → `PENDING`;
  3. `SCHEDULED`, `short_cover.applied: true`.
- Leitura direta no YouTube: `3O1Ft3PMZpI` privado, `publishAt 2026-12-18T15:00:00Z` (12:00 BRT), 17 s, título, descrição e 18 tags do pacote, `pt-BR`.
- `YAcuvP4Cupw`: data de publicação retirada por `videos.update(part=status)` fora da CLI, por ordem explícita do dono. Snapshot em `storage/live_sessions/2026-12-15-1/snapshots/YAcuvP4Cupw-antes-de-tirar-a-data.json`; leitura de volta: privado, sem `publishAt`, snippet e demais campos de status iguais. O registro local do candidato `594786c144ec877debf7` ainda diz `SCHEDULED` (não foi alterado).
- Sessão continua `FAILED_RECOVERABLE` no `daily.json` (os dois candidatos automáticos não foram publicados, de propósito).
- Lição: atraso na leitura de volta logo após o envio derruba a 1ª rodada do `publicar --publish-at`; rodar a mesma ordem de novo resolve. Vale virar spec (mais tentativas na conferência dos metadados de um vídeo recém-enviado).
- Tarefa do Studio (dono): vídeo relacionado do Short `3O1Ft3PMZpI` → `https://youtu.be/d93vTA2nsAQ`.
- Pendente: conferir depois das 12:00 que o Short ficou público; vídeo da corrida (envios do PS5 travados); privados antigos sem decisão.

## Prompt de retomada (2026-12-18, depois da troca)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Troca feita': conferir se o Short 3O1Ft3PMZpI ficou público às 12:00 de 18/12; depois, quando o vídeo da corrida terminar de processar, preparar a otimização dele."

## Vídeo da corrida destravou (2026-12-18 ~08:34 BRT)
- `rYb6eyKVrLQ` terminou de processar: 40 min 06 s, privado, sem data. `fURoXEeuu-w` (1º envio) continua com duração zero.
- Em segundo plano, só local: `daily 'preparar otimização do vídeo rYb6eyKVrLQ' --game 'gran turismo 7'`. Depois: revisar o pacote contra o conteúdo real (fatos do convite na spec 013 só valem se o vídeo for a corrida 4FUN). Aplicar só com a frase do dono `aplicar otimização do vídeo rYb6eyKVrLQ`; tornar público é decisão separada do dono.

## Corrida: preparação parou no download (2026-12-18 ~08:35 BRT)
- `preparar otimização do vídeo rYb6eyKVrLQ` falhou em segundos: o yt-dlp pede login para vídeo privado. `YTDLP_COOKIES` aponta para `Downloads/cookies (3).txt`, que existe mas não tem cookie de login (só 8 cookies anônimos). Nada foi gravado além da pasta vazia `storage/optimizations/rYb6eyKVrLQ/source`. Nada foi escrito no YouTube.
- Fatos lidos pela API: 40 min 06 s, 4K (3840×2160) a 59,94 fps, 14,15 GB, sem legendas, processado.
- Miniatura automática (1 quadro, `maxres`): Gran Turismo 7, oval com céu nublado, 7º de 8 naquele instante, pilotos com prefixo `NRBR_`. Confirma que é a corrida da Nitro Racing BR (spec 013). Um quadro não basta para título, capítulos e gancho.
- Caminhos para ter o conteúdo: (a) o dono autoriza deixar o vídeo **não listado** por alguns minutos para o download sem login, e depois ele volta a privado; (b) o dono exporta cookies novos do navegador para o mesmo arquivo; (c) arquivo local da gravação com `--source`.
- Pendente: decisão do dono sobre (a), (b) ou (c); depois, rodar de novo `preparar otimização do vídeo rYb6eyKVrLQ --game 'gran turismo 7'`.

## Corrida: 2ª tentativa e rascunho do SEO (2026-12-18 ~22:00–22:30 BRT)
- Short `3O1Ft3PMZpI`: **público desde as 12:00**, 415 views às 22:00.
- O dono salvou cookies novos em `Downloads/cookies.txt` (com login). O `.env` ainda aponta para `cookies (3).txt` (sem login); a rodada usou `YTDLP_COOKIES=` na linha de comando, sem editar o `.env`.
- `preparar otimização do vídeo rYb6eyKVrLQ` falhou de novo, agora por outro motivo: o login passa, mas o yt-dlp 2026.10.21 não resolve o desafio de JavaScript do YouTube ("n challenge solving failed", "Only images are available") e só enxerga as folhas de miniaturas. O componente que resolve (`--remote-components ejs:github`) não foi usado: a ação foi barrada nesta sessão. Nada escrito no YouTube.
- Caminho usado: folha de miniaturas `sb0` (320×180, 243 quadros, 1 a cada ~10 s), em `scratchpad/sb_corrida/`. **Sem áudio**; tempos com margem de ±10 s.
- **O que os quadros mostram (fatos):** GT7, lobby "4FUN (Toyota S-FR Concept '16)", "BB Raceway", 8 pilotos, vários com prefixo `NRBR_`. 00:09–05:06 classificação (saída dos boxes); 05:16 tabela com BertoRcsB em 2º; 05:46 "A qualificação terminou"; 06:55 largada em 2º. 2º até a volta 7; boxes ~10:43; 3º em 12:12–12:22; 8º de 13:02 a 15:40; 6º 15:50–19:08; 5º 20:27; 4º 22:36–24:35; boxes ~24:45 (volta 32) → 8º; 5º 28:13; 4º 30:11; 3º 31:21–31:41; boxes ~31:50 (volta 45); 4º 32:50–36:28; 5º em 36:38; tabela final 37:07 com o vencedor em 30:00 e BertoRcsB na 4ª linha; tela "4º BertoRcsB" 37:37–38:07.
- **Diferenças para o convite da spec 013:** a prova durou **30 minutos** (não 40) e as voltas são de ~31 s, o que não bate com High Speed Ring. Leitura do agente: a pista é Broad Bean Raceway ("BB Raceway" na tela); o dono precisa confirmar o nome. Causa da queda da volta 10 não é visível (em 12:32 o carro está a 68 km/h em 1ª, parece pit lane).
- Rascunho em `storage/optimizations/rYb6eyKVrLQ/texto-proprio-rascunho.json`: título "Larguei em 2º e caí pra último duas vezes. Dá pra voltar? | Gran Turismo 7 PS5" (78 caracteres), descrição com 13 capítulos, 20 tags (349/500).
- Próximo passo, só depois de o dono revisar o texto: `daily 'preparar otimização do vídeo rYb6eyKVrLQ' --game 'gran turismo 7' --texto-proprio storage/optimizations/rYb6eyKVrLQ/texto-proprio-rascunho.json` (local, mantém a capa atual) e, com a frase do dono, `daily 'aplicar otimização do vídeo rYb6eyKVrLQ'`. Tornar público ou agendar é decisão separada. Capa nova: não feita.

## Prompt de retomada (2026-12-18, noite)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: 2ª tentativa e rascunho do SEO': o rascunho de título, descrição e tags do vídeo rYb6eyKVrLQ está pronto e espera a revisão do dono; depois preparar com --texto-proprio e aplicar só com a frase dele."

## Corrida: pacote preparado (dono: "Aprovo o texto", 2026-12-18 noite)
- `daily 'preparar otimização do vídeo rYb6eyKVrLQ' --game 'gran turismo 7' --texto-proprio storage/optimizations/rYb6eyKVrLQ/texto-proprio-rascunho.json` → `READY_FOR_REVIEW`, pacote `storage/optimizations/rYb6eyKVrLQ/package-f7016c5c2f09c6be.json`, capa mantida (`art: SKIPPED`). Local; nada escrito no YouTube.
- Falta: a frase do dono `aplicar otimização do vídeo rYb6eyKVrLQ` (só metadados; não muda visibilidade). Depois: decisão do dono sobre tornar público ou agendar, capa nova e confirmação do nome da pista.

## Prompt de retomada (2026-12-18, pacote da corrida pronto)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: pacote preparado': o pacote do vídeo rYb6eyKVrLQ está em READY_FOR_REVIEW; aplicar só com a frase do dono 'aplicar otimização do vídeo rYb6eyKVrLQ' e depois tratar visibilidade e capa."

## Corrida: otimização aplicada (ordem do dono "Aplicar otimização", 2026-12-19)
- `daily 'aplicar otimização do vídeo rYb6eyKVrLQ'` → `VERIFIED`, `metadata_readback_matches: true`, `privacy_status: private`. Título, descrição com 13 capítulos e 20 tags no ar; leitura direta por `videos.list` confere.
- Não mudou: visibilidade (privado, sem data), capa (automática), idioma (`defaultLanguage` vazio e `defaultAudioLanguage: en-US` na leitura de 19/12; o certo é pt-BR).
- Pendente (dono): tornar público ou agendar; capa nova; idioma pt-BR; confirmar o nome da pista. Sobras: `fURoXEeuu-w` (envio com duração zero), `YAcuvP4Cupw` (Short fraco, privado), cortes de 02/12, `MKov0a_xup0`, `VxupzH0sz14`. O `.env` ainda aponta `YTDLP_COOKIES` para `cookies (3).txt`.

## Prompt de retomada (2026-12-19)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: otimização aplicada': o vídeo rYb6eyKVrLQ está com o SEO aplicado e privado; falta a decisão do dono sobre publicar ou agendar, a capa nova e o idioma pt-BR."

## Corrida: capa (dono: "Fazer a capa antes", 2026-12-19)
- `daily 'preparar capas' --videos rYb6eyKVrLQ` → `FALHOU: vídeo fora da lista auditada` (o inventário `covers.json` só tem vídeos públicos; privado não entra). Nada escrito.
- Prompt escrito à mão na gramática do universo `gran_turismo_7` (um carro de trás em 3/4, dia nublado, oval, sem selo, sem soldado): `storage/cover_inbox/rYb6eyKVrLQ/prompt.md`. Letreiro: linha pequena "LARGUEI EM 2º", principal "ÚLTIMO / DE NOVO". Referência da pintura (quadro borrado do storyboard, com HUD): `referencia-pintura.png` na mesma pasta.
- Próximo: o dono gera no app do Gemini e salva `gemini.png` nessa pasta. Conferir pelo checklist `conferencia-de-capa` (GT7: um carro, de dia, quase sem texto, nenhum soldado). Aplicar só com ordem do dono: `thumbnail apply --video-id rYb6eyKVrLQ --image <arquivo> --yes` (sem `--yes` é simulação); `receber capas`/`aplicar capas` não aceitam este vídeo enquanto ele for privado.

## Prompt de retomada (2026-12-19, capa)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: capa': conferir storage/cover_inbox/rYb6eyKVrLQ/gemini.png pelo checklist de capa de GT7 e, com a ordem do dono, aplicar no vídeo rYb6eyKVrLQ; depois idioma pt-BR e publicação."

## Corrida: 1ª capa do Gemini conferida (2026-12-19)
- O dono colou a imagem no chat (1280×720, WebP; não foi salva como `gemini.png` na caixa). Checklist `conferencia-de-capa`: carro único de trás em 3/4 ✓, dia ✓, sem soldado ✓, sem selo ✓, sem HUD ✓, marca pequena ✓; ✗ letreiro em 3 linhas ("LARGUEI EM 2º" + "ÚLTIMO" + "DE NOVO"), ✗ rodapé com nome do canal, ✗ "DAYTONA" escrito no muro (a pista do vídeo é BB Raceway); ressalva: imagem quase sem cor.
- Os dois ✗ de texto vieram do prompt v1 do agente (copiado da gramática antiga do universo GT7, que pede linha de abertura e assinatura). `prompt.md` corrigido: uma linha só "ÚLTIMO DE NOVO", sem assinatura, muros sem texto, cores vivas. O v1 ficou em `prompt-v1.md`.
- Pendente: o dono decide entre gerar de novo com o prompt corrigido ou usar a 1ª imagem mesmo assim; aplicar só com a ordem dele (`thumbnail apply --video-id rYb6eyKVrLQ --image <arquivo> --yes`).

## Corrida: o dono corrigiu a história (2026-12-19)
- Relato do dono (fonte primária): classificou em 2º, quase em 1º; **bateu no começo da prova (ele lembra da volta 5) e quebrou o carro inteiro**; no segundo stint foi de pneu duro e rodou o máximo; chegou a **tomar uma volta até do último**; recuperou e terminou em **4º, quase 3º**; no fim o pneu não aguentou porque forçou. O placar mostrava a parada na volta 7 (~10:43); a batida não aparece nos quadros que o agente leu.
- Erro do agente: "caí pra último duas vezes" (título aplicado), "cada parada me jogava pro fundo" (descrição) e o letreiro "ÚLTIMO DE NOVO" saíram só do placar, sem a causa. O dono reprovou o letreiro.
- 2ª capa do Gemini (colada no chat; uma linha, marca à direita, sem rodapé, muro sem "DAYTONA", grama verde): passa no checklist, menos nas palavras. O dono gostou da imagem. `prompt.md` agora pede "UMA VOLTA ATRÁS" (recomendação; falta o dono escolher).
- Rascunho novo do texto em `storage/optimizations/rYb6eyKVrLQ/texto-proprio-v2.json`: título "Bati, quebrei o carro e tomei uma volta. Dá pra buscar o pódio? | Gran Turismo 7 PS5"; capítulo "10:40 A batida e a parada para consertar o carro" **precisa da confirmação do minuto pelo dono**. No YouTube ainda está o título antigo.
- O scratchpad foi limpo (as miniaturas `sb_corrida/` sumiram) e os cookies de `Downloads/cookies.txt` já não autenticam: não deu para reler os quadros.
- Próximo: dono escolhe o letreiro e confirma o texto v2 → `preparar otimização ... --texto-proprio .../texto-proprio-v2.json` (local) → `aplicar otimização do vídeo rYb6eyKVrLQ` com a frase dele; capa nova salva como `gemini.png` → conferir → `thumbnail apply` com a ordem dele.

## Corrida: 3ª capa "UMA VOLTA ATRÁS" conferida (2026-12-19)
- Dono escolheu o letreiro "UMA VOLTA ATRÁS" e colou a imagem nova no chat (1344×756, WebP). Guardada em `storage/cover_inbox/rYb6eyKVrLQ/gemini-colada-no-chat.webp`; versão para envio `capa-uma-volta-atras-1280x720.jpg` (239 KB, sha256 `a92e4e135c5508ab…`).
- Checklist GT7: um carro de trás em 3/4 ✓, dia ✓, sem soldado ✓, sem selo ✓, sem HUD ✓, uma linha de 3 palavras ✓, sem rodapé ✓, muro sem nome de pista ✓, letreiro bate com a história ✓. **Ressalva:** a marca veio como logos desenhados pela IA (PS5 + Gran Turismo 7); a linha miúda embaixo de "GRAN TURISMO" está embaralhada e o símbolo GT está simplificado. Some no tamanho de miniatura. Veredito: aprovada com ressalva.
- Simulação feita: `thumbnail apply --video-id rYb6eyKVrLQ --image storage/cover_inbox/rYb6eyKVrLQ/capa-uma-volta-atras-1280x720.jpg` (sem `--yes`). Aplicar de verdade só com a ordem do dono.
- Ainda pendente: minuto da batida, aprovação do texto v2 (título e descrição), idioma pt-BR, visibilidade.

## Corrida: capa NÃO aplicada pelo sistema (ordem do dono "Aplicar a capa", 2026-12-19)
- `thumbnail apply --video-id rYb6eyKVrLQ --image ... --yes` → recusado de propósito pelo código (`legacy_write_gate`: "no OrderLedger authorization/readback path"). Nada foi escrito. A simulação sem `--yes` não passa por essa trava, por isso tinha "aceitado".
- Não há hoje caminho com registro de ordem para pôr uma capa do dono num envio manual **privado**: `aplicar capas` só aceita vídeo da lista auditada (públicos); o pacote `--texto-proprio` mantém a capa; a otimização completa exige baixar o vídeo. A trava não foi contornada (nada de `thumbnails.set` direto).
- Caminho usado: o dono envia a capa à mão no Studio. Cópia em `%USERPROFILE%\Downloads\capa-corrida-uma-volta-atras.jpg` (mesmo arquivo de `storage/cover_inbox/rYb6eyKVrLQ/capa-uma-volta-atras-1280x720.jpg`).
- Conferir depois: `contentDetails.hasCustomThumbnail` do vídeo deve virar `true`.
- Proposta para spec futura (mudança de código, pede OK): aceitar `--thumbnail <arquivo>` em `preparar otimização do vídeo --texto-proprio`, para a capa do dono entrar no pacote com ordem, snapshot e leitura de volta.

## Corrida: dono pediu "aplica lá e já coloca público" (2026-12-19)
- Leitura do YouTube: `rYb6eyKVrLQ` privado, sem data, título ainda o antigo ("caí pra último duas vezes"), 20 tags, `defaultAudioLanguage: en-US`. `hasCustomThumbnail: true`, mas a imagem servida é o quadro do jogo com placar (a capa que o envio do PS5 trouxe), **não** a "UMA VOLTA ATRÁS" (distância de hash 120/256). Ou seja: a capa nova não está no vídeo.
- Não existe comando do sistema com registro de ordem para (1) capa em envio manual privado nem (2) tornar público um envio manual: `thumbnail apply` é bloqueado de propósito; `live-session publish` diz que não promove a público; `aplicar capas` só aceita vídeo público auditado.
- Decisão do agente: não escrever fora dos comandos sem o dono dizer, com todas as letras, que aceita a escrita direta pela API (como foi feito para tirar a data do `YAcuvP4Cupw`). Pergunta feita ao dono; aguardando.
- Se ele aceitar: 1º `thumbnails.set` com `storage/cover_inbox/rYb6eyKVrLQ/capa-uma-volta-atras-1280x720.jpg` (conferir canal, guardar a capa atual em `storage/cover_inbox/rYb6eyKVrLQ/capa-anterior.jpg`, ler de volta esperando o atraso do CDN); 2º `videos.update(part=status)` para `public`, preservando os outros campos, com snapshot e leitura de volta. Capa sempre antes de público.

## Corrida: capa aplicada e vídeo público (ordem do dono "Pode, pela API", 2026-12-19 15:51 BRT)
- Escritas diretas pela API, fora dos comandos, com aceite explícito do dono: `thumbnails.set` com `capa-uma-volta-atras-1280x720.jpg` (leitura de volta: distância de hash 0/256) e depois `videos.update(part=status)` para `public` (leitura de volta: público, `publishedAt 2026-12-19T18:51:02Z`, título, descrição, tags e demais campos de status iguais).
- Estado anterior guardado em `storage/cover_inbox/rYb6eyKVrLQ/`: `capa-anterior.jpg` e `snapshot-antes-da-capa-e-publico.json`.
- Link: https://youtu.be/rYb6eyKVrLQ
- Pendente: título e descrição v2 (`storage/optimizations/rYb6eyKVrLQ/texto-proprio-v2.json`, espera aprovação e o minuto da batida); idioma pt-BR (hoje `en-US` no áudio); playlist "Gran Turismo 7"; entrar no próximo `auditar as capas` (agora é público); proposta de spec para capa do dono e visibilidade com registro de ordem.

## Prompt de retomada (2026-12-19, corrida no ar)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: capa aplicada e vídeo público': o vídeo rYb6eyKVrLQ está público com a capa nova; falta o dono aprovar o texto v2 e dizer o minuto da batida, e corrigir o idioma para pt-BR."

## Corrida: texto v2 aplicado (ordem do dono "Trocar pelo texto novo", 2026-12-19)
- `preparar otimização do vídeo rYb6eyKVrLQ --game 'gran turismo 7' --texto-proprio .../texto-proprio-v2.json` → pacote `package-28776648001891a3.json`; `aplicar otimização do vídeo rYb6eyKVrLQ` → `VERIFIED`, `metadata_readback_matches: true`, público. Leitura direta confere: título "Bati, quebrei o carro e tomei uma volta. Dá pra buscar o pódio? | Gran Turismo 7 PS5", descrição nova, 20 tags, capa própria.
- Ajuste do agente antes de preparar: o capítulo virou "10:40 Parada para consertar o carro depois da batida" (o dono não informou o minuto da batida; 10:40 é a parada lida no placar).
- Pendente: idioma pt-BR (`defaultAudioLanguage` segue `en-US`); playlist "Gran Turismo 7"; vídeo relacionado do Short `3O1Ft3PMZpI` (Studio); sobras privadas (`fURoXEeuu-w`, `YAcuvP4Cupw`, cortes de 02/12, `MKov0a_xup0`, `VxupzH0sz14`); `.env` com `YTDLP_COOKIES` antigo; proposta de spec (capa do dono e visibilidade com registro de ordem; mais tentativas na leitura de volta logo após o envio).

## Prompt de retomada (2026-12-19, corrida fechada)
"Retome specs/020-live-2026-12-15/handoff.md, seção 'Corrida: texto v2 aplicado': o vídeo rYb6eyKVrLQ está público com capa e texto novos; restam idioma pt-BR, playlist e as sobras privadas, tudo dependendo da ordem do dono."

## Corrida: idioma e playlist (ordem do dono "corrige o idioma para português e coloca na playlist", 2026-12-19)
- Escritas diretas pela API (não há comando do sistema para isso), com snapshot em `storage/optimizations/rYb6eyKVrLQ/snapshot-antes-do-idioma-e-playlist.json`. Antes: `defaultLanguage: pt-PT`, `defaultAudioLanguage: en-US`.
- Idioma: `update_video_metadata` do projeto com o snippet completo, só mudando o idioma → `pt-BR` nos dois campos. A 1ª leitura de volta veio atrasada (ainda `pt-PT`/`en-US`); 20 s depois confirmou `pt-BR`/`pt-BR`, título, descrição e tags intactos.
- Playlist "Gran Turismo 7" (`PL7grmeoXaElnUGZJvmOL6k8k36OzXAFe_`, pública): vídeo incluído e conferido por `playlistItems.list`.
- O dono também escreveu "Publica como publica": o vídeo já estava público desde 15:51; nada a fazer.
- Lição repetida: a leitura de volta logo depois de uma escrita pode vir atrasada; esperar 10 a 20 s antes de concluir que falhou.
