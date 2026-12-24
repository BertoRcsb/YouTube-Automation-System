# Handoff — Spec 019 (live de 2026-12-14, Everon no inverno hardcore, N1)

Data: 2026-12-14 ~20:20 BRT · Estado: **preparada** (sessão `2026-12-14-1`, `READY_FOR_REVIEW`). Nenhuma escrita remota.

## Spec (N1)
Objetivo: pacote da live de hoje pronto para `live ativa` · Por quê: ordem do dono ("preparar a live de hoje") · Pronto quando: sessão em `READY_FOR_REVIEW`, pesquisa completa, título novo mostrado ao dono, capa conferida e anexada · Restrições: nenhuma escrita remota; não mexer na sessão `2026-12-13-1` (o `live finalizada` dela rodava em outra janela); sem vidIQ.

## Decisões do dono (nesta conversa)
- Cenário igual ao de ontem: "Everon no inverno: o esquadrão tenta tomar Everon inteira, servidor no modo hardcore".
- Capa: tentar as duas — (A) automática e (B) prompt para o app do Gemini.
- Título: o sistema sugere.

## Feito
- `daily 'preparar a live' --cenario '<cenário>'` → sessão `2026-12-14-1`, pesquisa COMPLETA (10 BR + 10 internacionais, 25 do histórico próprio), pacote `live-a38586d9….json`.
- Capa A gerada pelo Codex (`thumbnail-auto.jpg`, sha256 `752623c7…`), conferida pela skill `conferencia-de-capa` (GPNVG-18 abaixado com 4 tubos em fileira, SR-25 reto, dia claro, só "EVERON", marca pequena, sem selo) e anexada como **provisória** com `anexar thumbnail --confirm-art` (`valid: true`).
- Prompt da capa B em `storage/live_sessions/2026-12-14-1/thumbnail-prompt.md`; folha do óculos para anexar no Gemini: `storage/reference_assets/nvg_gpnvg18/sheet.png`.

## Verificado
- `research_status: COMPLETA`, `term_coverage.ok: true`, tags com 500 caracteres.
- Arte: 1280×720 JPEG, `issues: []`, `attested: true`.

## Pendente
- **Título:** o gerado ("Everon no inverno | Arma Reforger PS5 AO VIVO", `title_source: own_shapes`) é genérico, sem gancho. Sugestões entregues ao dono; se ele escolher uma, rodar de novo `preparar a live --session-id 2026-12-14-1 --cenario '<cenário>' --title '<título>'` com `DAILY_ART_AI=0` e **reanexar** a capa escolhida (handoff da spec 015 mostra que é preciso).
- **Capa B:** se o dono mandar a imagem do Gemini, conferir pelo checklist e anexar com `anexar thumbnail --session-id 2026-12-14-1 --thumbnail <arquivo> --confirm-art`.
- Descrição com 3.603 bytes (alvo ~5.000): pendência conhecida do gerador.
- Na hora da live (OBS no ar): só com a frase do dono, `daily 'iniciar'` ou `daily 'live ativa'`.

## Prompt de retomada
"Retome specs/019-live-2026-12-14/handoff.md: Short da .50 agendado (kZv4mhRE_-4, 17/12 12:00); falta a tarefa do Studio. Não publicar os outros candidatos desta sessão."

## Troca da capa (ordem do dono, 2026-12-14 ~20:40)
- Pedido: "mude essa thumbnail e coloque realista no lugar e deixe a imagem mais caótica de guerra".
- Prompt de hoje ajustado só em estilo (foto real de fotojornalista, sem brilho de IA) e cena (combate caótico: esquadrão avançando, blindados disparando e em chamas, helicóptero, morteiros, casas pegando fogo). Travas do óculos e do fuzil mantidas. O prompt usado está em `storage/live_sessions/2026-12-14-1/thumbnail-prompt-realista.md`.
- Duas gerações pelo Codex com a folha `sheet.png` (uso do dia: 3). As duas passaram no checklist `conferencia-de-capa`:
  - `thumbnail-realista-1.jpg`: mais caótica, acabamento ainda brilhante;
  - `thumbnail-realista-2.jpg` (sha256 `330a3485…`): mais fotográfica, **anexada** no lugar da `thumbnail-auto.jpg` (`valid: true`).
- Gerada fora do `preparar a live` (script local chamando `CodexCliImageProvider`), sem mudar o código nem o estilo `estudo_018`. Se o dono quiser esse visual sempre, isso é mudança no `thumbnail_universe.yaml` e pede spec e OK.

## Letreiro BRUTAL! (ordem do dono, 2026-12-14 ~20:47)
- Pedido: "Retire a palavra everon e coloque a palavra Brutal! no lugar".
- Nova geração pelo Codex com duas referências (folha `sheet.png` + `thumbnail-realista-2.jpg`) e o prompt da realista-2 com o letreiro "BRUTAL!" (`thumbnail-prompt-brutal.md`). Cena, soldado, óculos e fuzil mantidos; checklist ok.
- **Capa anexada agora:** `thumbnail-brutal-1.jpg` (sha256 `4c8ce35f…`, `valid: true`).

## Título novo (ordem do dono "melhore o titulo", 2026-12-14 ~20:55)
- Título: **"Inverno brutal em Everon: até onde a gente chega no hardcore? | Arma Reforger PS5 AO VIVO"** (89 caracteres), escolhido para casar com o "BRUTAL!" da capa e manter "Everon" e "hardcore" (fatos confirmados) na busca.
- `DAILY_ART_AI=0 preparar a live --session-id 2026-12-14-1 --cenario '<cenário>' --title '<título>'` → `READY_FOR_REVIEW`, `title_source: owner`, `title_gate: true`, termos ok, 1ª linha da descrição = título.
- Capa `thumbnail-brutal-1.jpg` reanexada (`valid: true`).
- `iniciar --so-checar`: tudo OK (sessão, idade, pacote, capa, disco, leitor de cenas, IA de texto).
- Pendente: só a frase do dono `iniciar` ou `live ativa` com o OBS no ar.

## live ativa (ordem do dono, 2026-12-14)
- `daily 'live ativa' --session-id 2026-12-14-1` → **VERIFIED** na 1ª tentativa: live `oK4LCLI0YJ8`, `metadata_readback_matches: true`, `thumbnail_readback_matches: true`, `thumbnail_policy: custom`, sessão `LIVE_ACTIVE`.
- Leitura direta (`inspect-video`): título novo, 29 tags, `defaultAudioLanguage: pt-BR`, `privacyStatus: public`, capa nova (`?v=6b20900d`).
- Próximo: ao fim da live, só com a frase do dono, `daily 'live finalizada' --session-id 2026-12-14-1 --live-id oK4LCLI0YJ8` em segundo plano (timeout ≥ 9000 s; leva 1 h+).

## live finalizada (ordem do dono, 2026-12-14 23:34)
- 1ª rodada (`timeout 9600`): VOD não estava pronto às 23:34; ficou disponível e baixou até ~01:58 (5902 s, 1080p60, 3,4 GB). Análise e transcrição ok; cortada pelo timeout (exit 124) no leitor de cenas. Nada escrito.
- 2ª rodada (mesma sessão/ordem, `timeout 14400`): reaproveitou fonte e análise. Short automático `0aef4191cf3e44f767da`, 15 s (60:44–60:59), título "E agora?", enviado como `9GB31oc2Myk` (privado), vaga 16/12 12:00 BRT; `publicar` parou em **`REMOTE_METADATA_MISMATCH` → PENDING**. Estado: `FAILED_RECOVERABLE`.
- **Revisão por quadros: o Short automático é ruim** (4 de 6 quadros são a tela do mapa, sem combate; descrição cita fala mal transcrita). **Não retomar a publicação dele.** `9GB31oc2Myk` segue privado e sem agenda no canal; excluir é fora do escopo (o dono pode apagar no Studio).
- Revisão dos picos (quadros): 09:05 só luneta parada; 41:45 base; 49:57 noite/mapa; 01:26 vila com homem desarmado (provável civil); 01:33 modo de construção (não é apoio de fogo); 01:11 toma tiro e se enfaixa. **Melhor: 01:15:12–01:16:52, M2HB .50 (12,7×99 mm, HUD) atirando de trás dos sacos de areia contra a vila; fita 52→0, recarrega, 96→13.** Fala em 01:15:14: "Agora que eu estou armado mesmo, eles não aparecem não."
- Em andamento (local): `preparar os shorts --reabrir --trecho 01:15:12-01:15:58 --titulo-short 'Agora que eu tô na .50, eles não aparecem?'`.
- Para publicar só o novo: `daily publicar --session-id 2026-12-14-1 --candidate-id <novo>` (sem `--candidate-id`, o ruim também entraria). Só com a frase do dono.
- Resultado (local): candidato **`ccd778dbe26baedf5628`** (dono/trecho), 01:15:12–01:15:58, 46 s, 1080×1920, 60 fps, áudio ok (média −26 dB), QC `passed`, título "Agora que eu tô na .50, eles não aparecem? #armareforger #gaming #milsim #ps5". Quadros conferidos: M2HB atirando, fita 52→0. Imagem com faixas pretas (regra de não ampliar acima de 1,0; é o padrão dos trechos do dono).
- O `--reabrir` também gerou dois automáticos ruins sem ordem: `d681244b7b5d44c660f0` (09:04, luneta parada) e `10181bb878c628a3d614` (41:44, base). **Não publicar.**
- **Pendente (dono):** dizer `publicar` → `daily publicar --session-id 2026-12-14-1 --candidate-id ccd778dbe26baedf5628` (pega a próxima vaga livre, máx. 1 Short/dia). Depois, tarefa do Studio: vídeo relacionado.

## publicar (ordem do dono, 2026-12-15 03:46)
- `daily publicar --session-id 2026-12-14-1 --candidate-id ccd778dbe26baedf5628` → **SCHEDULED**: `kZv4mhRE_-4`, vaga **17/12 12:00 BRT** (15:00Z; a de 16/12 ficou com o candidato ruim `0aef…`), 47 s, capa de Short aplicada. Leitura direta: título certo, `pt-BR`, privado até a hora agendada.
- Tarefa do Studio: vídeo relacionado em https://studio.youtube.com/video/kZv4mhRE_-4/edit → o sistema sugere o vídeo da semana `d93vTA2nsAQ`.
- Ficam sem publicar: `0aef4191cf3e44f767da` (`9GB31oc2Myk`, privado, PENDING; o dono pode apagar no Studio), `d681244b7b5d44c660f0` e `10181bb878c628a3d614`. Nunca rodar `publicar` desta sessão sem `--candidate-id`.
- Sessão em `FAILED_RECOVERABLE` por causa desses candidatos parados; é esperado.
