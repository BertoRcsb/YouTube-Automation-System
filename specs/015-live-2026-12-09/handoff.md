# Handoff — Spec 015 (live de 2026-12-09, Everon no inverno, N1)

Data: 2026-12-09 ~22:35 BRT · Estado: **`live ativa` aplicado e verificado** (live `sUPsGxcGVrE`, sessão `2026-12-09-1`, `LIVE_ACTIVE`).

## Spec (N1)
Objetivo: pacote da live de hoje aplicado na transmissão · Por quê: ordem do dono · Pronto quando: `VERIFIED` com readback de metadados e capa · Restrições: só a sessão `2026-12-09-1`; nenhum outro vídeo.

## Feito
- `preparar a live --cenario 'Everon no inverno'` → sessão `2026-12-09-1`, pesquisa COMPLETA (a 1ª rodada saiu INCOMPLETA por erro de keyring na minha execução; refeita com `PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring`).
- Capa do dono (GPT, "A VILA ESTÁ / CERCADA / AO VIVO", prompt do gerador da spec 014 com ação e fundo ajustados à mão, texto reeditado em sans branca grunge) convertida para JPEG 1280x720 em `thumbnail-owner.jpg` (sha256 `dd423a08ae65…`) e anexada com `daily 'anexar thumbnail' --session-id 2026-12-09-1 --thumbnail <arquivo>` (o `--thumbnail` agora é obrigatório).
- Título trocado a pedido do dono: "A vila está cercada: Everon no inverno | Arma Reforger PS5 AO VIVO" (66 caracteres), com `DAILY_ART_AI=0` e capa reanexada.
- `live ativa` (ordem do dono): 1ª e 2ª tentativas `PENDING` (o canal seguia com o título "LIVE"); a 3ª, mesma sessão/ordem, `VERIFIED`. É o mesmo padrão da spec 012, provavelmente atraso logo depois de a live abrir.

## Verificado
- `metadata_readback_matches: true`, `thumbnail_readback_matches: true`, `thumbnail_policy: custom`, sessão `LIVE_ACTIVE`.
- Leitura direta pela API depois do VERIFIED: ver o relatório final da conversa (título, tags, descrição).

## Pendente
- Ao fim da live: `daily 'live finalizada' --session-id 2026-12-09-1` (máximo 1 Short por dia; o slot de 2026-12-10 12:00 já tem o Short `qGRGSsB12iQ` da sessão 2026-12-08-4 → conferir `daily status`).
- Descrição abaixo do alvo de ~5000 bytes (pendência conhecida).
- Gerador: frase e ação do banco são sorteadas separadas (hoje "A VILA ESTÁ CERCADA" veio com "base inimiga invadida"); a tipografia T3 (placa de concreto) não agradou. Ajustes pedem OK.

## Prompt de retomada
"Retome specs/015-live-2026-12-09/handoff.md: sessão 2026-12-09-1 em LIVE_ACTIVE (live sUPsGxcGVrE, VERIFIED); ao fim, `live finalizada --session-id 2026-12-09-1`."

## live finalizada e Shorts (2026-12-10, ordens do dono)
- 1ª rodada (23:26): `invalid_grant` no OAuth → VOD não baixou. Relogin com `YOUTUBE_OAUTH_MODE=write YOUTUBE_OAUTH_INCLUDE_ANALYTICS=1 python -u -m src.interfaces.cli.main oauth` (sem `-u`/`PYTHONUNBUFFERED` a URL não aparece no log redirecionado) e URL aberta via `powershell.exe Start-Process`.
- 2ª rodada: VOD 3447 s, 1080p60 AV1, 2,6 GB (áudio baixou a ~30 KB/s, ~35 min); 11 capítulos; `shorts: SEM_TRECHOS_ELEGÍVEIS` (o ranking automático não viu combate).
- Revisão por quadros dos picos (ordem "Revise os picos"): combate real em 00:38:02 (granada, inimigos na linha de árvores), 00:41:08 (tiros de luneta, morteiro com gás) e 00:47:13 (noite, tracers, sangue na neve). Dono escolheu "os dois" primeiros.
- Short 1: `live finalizada --trecho 00:38:02-00:38:40 --titulo-short 'Joguei a granada… e o cara ainda tava vivo'` → `ebYSmsPFFHg`, 39 s, 11/12 12:00 BRT. **Bug:** o título saiu da fala ("“ala o pô ala o inimigo”…") porque o título do dono só valia sem fala no trecho. Corrigido em `daily_media.py` (o título do dono tem prioridade) + teste `test_owner_short_title_wins_over_speech_inside_the_segment` (70 testes do arquivo passam). Título do `ebYSmsPFFHg` trocado pela API (`update_video_metadata`, só o título; descrição, tags e `publishAt` preservados; readback conferido). A descrição continua citando as falas do trecho.
- Short 2: `live finalizada` não refaz mídia em sessão CLEANED; usado `preparar os shorts --reabrir --trecho 00:41:08-00:41:40 --titulo-short 'Ataque de morteiro com gás: se ver isso, corre'` + `publicar` → `9t_UO0JfU_U`, 33 s, 12/12 12:00 BRT, capa de Short aplicada, título correto no readback.
- Pendente: tarefas manuais do Studio (vídeo relacionado → https://youtu.be/sUPsGxcGVrE) em https://studio.youtube.com/video/ebYSmsPFFHg/edit e https://studio.youtube.com/video/9t_UO0JfU_U/edit; arquivo de Reel/TikTok só existe para o Short 1 (`social/73b23b16f0fcf43914c7.mp4`) — o caminho `publicar` não gera o pacote social. Commit da correção junto com o `--titulo-short` da spec 012 (ainda sem commit) só com "pode commitar".
