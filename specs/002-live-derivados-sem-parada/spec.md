# Spec 002 — Live → derivados → publicação sem parada

> Nível N3 · Data: 2026-12-01 · Estende a [spec 001](../001-live-ponta-a-ponta/spec.md), já implementada no commit `d5e76f4`.
> Ordem do dono (2026-12-01): pesquisa forte, título humano, descrição de até 5.000 caracteres e tags coerentes; thumbnail fiel às referências; Shorts e vídeo editado publicados agendados sem interrupção; Instagram e TikTok só preparados.

## Contexto e problema

Fatos (levantamento de 2026-12-01):

| # | Fato | Fonte |
|---|---|---|
| F1 | Nenhum critério de aceite da spec 001 foi provado em uso real. Em 29/11, `live finalizou` terminou em `FAILED_RECOVERABLE`; em 30/11, a sessão nunca foi finalizada. | `storage/live_sessions/2026-11-2{9,30}-1/daily.json` |
| F2 | Em 01/12, às 19:50, a pesquisa falhou em 0,4 s e o pacote saiu `READY_FOR_REVIEW` com descrição de 350 bytes. Às 22:07, a mesma pesquisa funcionou: 10 BR, 10 internacionais e 25 vídeos do canal. A causa é desconhecida, porque só o nome da exceção é guardado. | `daily_workflow.py:345-349` |
| F3 | A descrição editorial só chega a 4.500 bytes com pelo menos 2 fatos confirmados pelo dono. Sem eles, fica em cerca de 3,4 kB. | nota da spec 001; pacote de 01/12 com 3.369 bytes |
| F4 | O título da live sai do template: `ARMA REFORGER PS5 AO VIVO | Nova York 🇧🇷`. | pacote de 01/12 |
| F5 | A geração da thumbnail falhou com `gemini: indisponível` e caiu no prompt. Os logos oficiais ARMA REFORGER e PS5 não existem em `assets/branding`. | `daily_art.py:156`, `assets/` |
| F6 | Os momentos são escolhidos por energia de cena e de áudio. O Whisper vem desligado e a detecção do kernel não é usada no fluxo diário. | `daily_media.py:233,355,1078`, `daily_graph.py:109` |
| F7 | Não existe entrada para trechos indicados pelo dono. O kernel já aceita `markers.json` manual ("manual authoring always wins"). | `live_nodes.py:146-170` |
| F8 | A agenda tem 1 Short por dia às 20:00, corte em D+1 às 12:00 e gameplay em D+2 às 12:00. `assign_slots` aceita só um horário por formato. | `publication_schedule.py`, YAML |
| F9 | Corte e gameplay saem em `veryfast` com CRF 18. O Short já sai em `slow` com CRF 14, no modo `honest_graphic`: sem recorte nem ampliação (correção feita na implementação, T008). O VOD é baixado com `bv*[height>=720]+ba`, sem teto de altura. | `daily_media.py:815-825`, `shorts_renderer.py:355`, `ytdlp_downloader.py:107` |
| F10 | `otimizar o vídeo` existe e nunca foi executado em real. A spec 001 (RF-06) inclui thumbnail, enquanto o `origins.md` diz "nunca altera a thumbnail". | `daily_commands.py:96`, `origins.md` |
| F11 | Já existe código de publicação direta no Instagram e no TikTok, sem configuração. O TikTok público exige auditoria do app. | `src/infrastructure/social/direct.py:94` |

## Objetivo

Com as ordens que já existem (`preparar a live`, `live ativa`, `live finalizada`, `otimizar o vídeo`), o canal recebe:

- um pacote de live com aparência humana e coerente, derivado da pesquisa;
- uma thumbnail no padrão das referências;
- Shorts e vídeo editado da live, publicados e agendados sem parada intermediária;
- arquivos prontos para Instagram e TikTok.

## Para quem

Ronan (dono do canal Berto RCSB Plays | J4CKASS) e o público PT-BR de games, geek e nerd. O foco é Arma Reforger, mas outros jogos também são atendidos.

## Requisitos funcionais

- **RF-01 — Pesquisa ruidosa.**
  - Falha de pesquisa registra a mensagem e o traceback curto e tenta de novo uma vez.
  - Se continuar incompleta, o pacote recebe `research_status=INCOMPLETA` e a CLI mostra um aviso em destaque antes do JSON.
  - Uma nova `preparar a live` refaz a pesquisa.
- **RF-02 — Núcleo de termos comum.**
  - Título, tags e descrição saem de um mesmo núcleo de termos, ranqueado pela pesquisa (canal próprio, BR e internacional) e pelo histórico.
  - O núcleo inclui camadas de jogo, modo (PVP/PVE, coop, milsim, tático), plataforma e nicho (gameplay, jogos, geek/nerd).
  - O pacote registra a cobertura: cada termo do título aparece nas tags e na descrição.
  - Nenhum modo é prometido se o conteúdo não o entrega (`origins.md`).
- **RF-03 — Cenário do dia.** Aceitar `o cenário de hoje é <texto>` e `--cenario "<texto>"`. O texto vira contexto confirmado e entra na descrição como fato. Com isso, a descrição pode chegar à faixa de 4.500 a 5.000 bytes.
- **RF-04 — Título humano.**
  - Sem IA paga: os candidatos saem só de fatos confirmados, nesta ordem: gancho, cenário, campanha e, por último, mapa com servidor.
  - O formato é escolhido pela mediana de views das lives do próprio canal. Em 01/12, "gancho primeiro" teve mediana de 125 views; "jogo primeiro", de 89.
  - O gate rejeita: o modelo da série só com o mapa, a repetição do diferencial de uma das últimas 5 lives, PvP prometido numa sessão PvE e mais de 100 caracteres.
  - Se nenhum título passar, sai o modelo da série com `title_gate=false` e aviso, sem bloquear (decisão revisada na implementação).
- **RF-05 — Momentos melhores.** No pós-live, os Shorts são escolhidos por fala com apoio visual: transcrição local (Whisper) cruzada com picos visuais, que é a análise do `daily_media`. A ordem é: trechos do dono, depois fala/visual, depois energia de cena e áudio. Um candidato com sobreposição de 50% ou mais com outro já escolhido é descartado. O Whisper fica ligado no pós-live (decisão D-01 revisada na implementação).
- **RF-06 — Trechos do dono.** `--trecho HH:MM:SS-HH:MM:SS`, repetível, em `live finalizada` e `preparar os shorts`. Esses trechos viram os primeiros Shorts, com prioridade sobre a detecção.
- **RF-07 — Agenda.**
  - Shorts: 2 por dia, às 12:00 e às 20:00 BRT, a partir do dia seguinte.
  - Vídeo editado (corte): D+1, às 17:00.
  - Gameplay longa: D+2, às 17:00.
  - Slots ocupados ou com menos de 15 minutos de antecedência são pulados.
  - Tudo é configurável no YAML.
- **RF-08 — Thumbnail fiel às referências.**
  - A composição final reproduz o layout das duas referências: logos PS5 | ARMA REFORGER no canto superior esquerdo, manchete branca condensada e desgastada à esquerda, linha "AO VIVO" (só na live) e rodapé "BERTO RCSB PLAYS | J4CKASS".
  - A IA gera só a cena. **Emenda de 2026-12-04 (spec 004):** na capa da live, a IA também desenha texto e logos dentro da imagem; esta regra vale para Shorts, cortes e gameplay.
  - Os logos vêm de PNGs oficiais em `assets/branding`; sem eles, a arte fica marcada `official_logos_verified=false`.
  - Se a geração falhar, o dono recebe o prompt (regra da spec 001).
- **RF-09 — Thumbnail de Short.**
  - Capa 1080×1920 composta a partir do quadro mais nítido do próprio trecho, com manchete curta no estilo da família Short.
  - Aplicada por `thumbnails.set`, com readback.
  - Se a API recusar, o Short segue publicado e a tarefa vai para a lista manual do Studio.
- **RF-10 — Pacote para redes.**
  - Para cada Short publicado: um MP4 1080×1920 (H.264/AAC) e as legendas do Instagram e do TikTok, em `storage/live_sessions/<sessão>/social/`.
  - Nenhuma chamada de API das redes.
- **RF-11 — Qualidade máxima.**
  - Render final de corte e gameplay com preset `slow` e CRF 16.
  - FPS igual ao da fonte, sem ampliar acima de 1,0 em corte e gameplay.
  - VOD baixado na maior resolução disponível.
  - Short: mantém o render existente (`slow`, CRF 14, `honest_graphic`, sem ampliação).
- **RF-12 — Sem parada.**
  - `live finalizada` vai do VOD até o readback `SCHEDULED` de cada item, retomando do ponto onde parou.
  - Um item que falha não bloqueia os demais. A falha fica registrada com a mensagem.
- **RF-13 — `otimização máxima` de vídeo enviado.**
  - A ordem `otimização máxima do vídeo <id|link>` (sinônimo de `otimizar o vídeo`) funciona em um vídeo real.
  - Sempre troca a thumbnail por uma nova, no padrão das referências (decisão do dono em 2026-12-01, D-05).
  - Se a arte não for gerada, mantém a thumbnail atual, entrega o prompt e aplica só os metadados.
  - Visibilidade e `defaultAudioLanguage` continuam preservados.

## Requisitos não funcionais

- **RNF-01** — Valem todas as invariantes de escrita do `origins.md`: snapshot, `OrderLedger`, SHA-256, claim, readback, rollback e idempotência.
- **RNF-02** — O custo de IA fica dentro dos tetos da constituição (VIII): Whisper local, texto até US$ 0,10/dia e imagem com no máximo 3 tentativas por família.
- **RNF-03** — Nada é inventado. Cada termo e cada fato é rastreável à pesquisa, à transcrição, aos eventos ou ao dono.

## Fora de escopo

- Publicar via API no Instagram ou no TikTok.
- Automatizar o YouTube Studio.
- Editar o vídeo original.
- vidIQ (só por ordem do dono).

## Pronto quando

- [ ] **CA-01** — Pesquisa simulada com falha: a CLI mostra o aviso, o pacote traz `research_status=INCOMPLETA` e a mensagem do erro, e houve 1 nova tentativa.
- [ ] **CA-02** — Teste com pesquisa gravada (fixture da sessão de 01/12) e `--cenario "<2 frases>"`: o título passa no gate, a descrição tem entre 4.500 e 5.000 bytes, as tags somam no máximo 500 caracteres e `term_coverage=true`. Termo = frase do `term_core`, normalizada sem caixa e sem acento. Na próxima live real, a mesma conferência é feita pela saída da CLI.
- [ ] **CA-03** — Teste do gate de título: rejeita `ARMA REFORGER PS5 AO VIVO | <mapa> 🇧🇷` e títulos repetidos.
- [ ] **CA-04** — `live finalizada --no-publish --trecho A --trecho B` sobre o VOD real:
  - os 2 primeiros Shorts são exatamente A e B;
  - pelo menos mais 2 Shorts com `moment_source=speech` e evidência de transcrição;
  - 1 vídeo editado;
  - zero escrita remota.
- [ ] **CA-05** — Teste da agenda: 5 Shorts, 1 corte e 1 gameplay de uma live do dia D ficam em D+1 12:00 e 20:00, D+2 12:00 e 20:00 e D+3 12:00; o corte em D+1 17:00; a gameplay em D+2 17:00. Caso extra: com D+1 12:00 ocupado, o 1º Short vai para D+1 20:00 (e não para D+2).
- [ ] **CA-06** — Thumbnail da live: com os logos presentes, cada caixa do gabarito (logos, manchete, "AO VIVO", rodapé) tem centro e tamanho a no máximo 3% da largura e da altura da imagem em relação ao gabarito. Sem os logos, sai com `official_logos_verified=false`.
- [ ] **CA-07** — Dois testes com gateway falso. No primeiro, a API aceita e `short_cover.applied=true` após o readback. No segundo, a API devolve 4xx: o Short continua `SCHEDULED`, `applied=false` e a tarefa manual é registrada. Em real, o resultado observado no 1º Short fica registrado em `research.md`.
- [ ] **CA-08** — Pasta `social/`: um MP4 por Short, validado por ffprobe (1080×1920, h264, aac, FPS igual ao da fonte), e legendas IG (até 2.200) e TikTok (até 2.200).
- [ ] **CA-09** — Corte e gameplay saem com `-preset slow -crf 16 -profile:v high`, áudio AAC a 48 kHz e 256 kbps, sem filtro de escala e sem mudança de FPS. O QC (`_valid_render_probe`) garante FPS e resolução iguais ou menores que os da fonte. O bitrate fica registrado no probe e **não é gate**: com CRF, um bitrate baixo indica cena simples, não perda de qualidade.
- [ ] **CA-10** — `live finalizada` real, sem `--no-publish`: todos os itens em `SCHEDULED` com readback nos slots do RF-07. Rodar de novo não cria upload.
- [ ] **CA-11** — `otimização máxima do vídeo <id>` real: metadados e thumbnail nova aplicados com readback; visibilidade preservada. Em teste, quando a arte falha, a thumbnail atual permanece e o prompt é entregue.
- [ ] **CA-12** — `pytest`, `make lint` e `make typecheck` verdes.
- [ ] **CA-13** — Teste de guarda de modo: numa sessão PvE, nenhum título ou tag afirma "PVP ao vivo". O termo PVP só aparece no convite já aprovado ("curte PVP? testa o nosso PVE") e na lista de busca.
- [ ] **CA-14** — Teste de mesclagem: com 2 `--trecho`, 3 momentos de fala (1 contido num trecho do dono) e 3 de energia (1 sobreposto a um trecho do dono), saem 5 momentos: 2 do dono, 2 de fala e 1 de energia.

## Crivo da pesquisa

| Item | Classificação | Fonte |
|---|---|---|
| A pesquisa funciona com OAuth válido | Fato (01/12, 22:07) | execução de diagnóstico |
| A causa da falha das 19:50 | Desconhecido | só o nome da exceção foi guardado |
| `thumbnails.set` aceita Shorts | Fato (documentação oficial); exibição e exigência de canal verificado são suposições | [research.md](research.md) |
| 1080p: cerca de 8 Mbps a 30 fps e 12 Mbps a 60 fps | Fato | [YouTube Help 1722171](https://support.google.com/youtube/answer/1722171) |
| O VOD do canal está em resolução acima de 1080p | Desconhecido; medir com ffprobe no primeiro download | — |

## Clarificações respondidas (2026-12-01)

- Prioridade: consertar primeiro a live de hoje. Feito: pesquisa completa, 3.369 bytes, thumbnail indo para o prompt.
- Redes: só preparar os arquivos.
- Agenda: Shorts às 12:00 e às 20:00, editado em D+1 17:00, gameplay em D+2 17:00.
- Nível: N3.
- Descrição de hoje: seguir com 3,4 kB, sem fatos extras.
- `otimização máxima`: sempre troca a thumbnail (D-05).
