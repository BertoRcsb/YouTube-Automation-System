# Handoff — Spec 012 (preparar a 2ª live de 2026-12-08, N1)

Data: 2026-12-08 ~20:57 BRT · Estado: **`live ativa` aplicado e verificado às 23:34 (live `SMIB29g0i5s`)**; a preparação das 20:57 foi só local. É a segunda live do dia, mais curta; a primeira foi a sessão `2026-12-08-1` (live `l78A3j86HPg`, spec 011).

## Spec (N1)
Objetivo: pacote da 2ª live pronto para `live ativa` · Por quê: segunda transmissão no mesmo dia precisa de sessão, título e capa próprios · Pronto quando: sessão `2026-12-08-2` em `PREPARED`, pesquisa `COMPLETA`, título do dono no pacote e capa anexada · Restrições: só local; não tocar na sessão `2026-12-08-1`.

## Decisões do dono (2026-12-08)
- Cenário: Everon no inverno (o mesmo da 1ª live).
- Título: "Segundo round em Everon: o frio perdoa quem volta? | Arma Reforger PS5 AO VIVO" (78 caracteres).
- Capa: reusar a da 1ª live de hoje ("QUANTO TEMPO / VOCÊ AGUENTA?").

## Feito
- `DAILY_ART_AI=0 daily 'preparar a live' --cenario 'Everon no inverno' --title '…' --detail 'Segunda live de hoje, sessão mais curta' --detail 'A primeira live de hoje está em https://youtu.be/l78A3j86HPg'` → sessão `2026-12-08-2`, `READY_FOR_REVIEW`. `DAILY_ART_AI=0` porque a capa já estava escolhida (sem tentativa de gerar arte por IA).
- Capa copiada de `2026-12-08-1/thumbnail-owner.jpg` para `storage/live_sessions/2026-12-08-2/thumbnail-owner.jpg` e anexada com `daily 'anexar thumbnail' --session-id 2026-12-08-2`.
- Pacote final: `storage/live_sessions/2026-12-08-2/packages/live-3b40febe483266ec678bc89a2caa120b1c38031b86a09b471c9667294520ab87.json`.

## Verificado
- Fase `PREPARED`; sem `live_order`, `live_result` nem `live_id`; sem `snapshots/` nem `remote_attestations.json` na sessão 2 (nenhuma escrita remota).
- Pesquisa `COMPLETA`: 10 BR + 10 internacionais, 25 vídeos próprios.
- Título exato no pacote; `thumbnail_policy: custom`, capa 1280x720 JPEG, sha256 `57128da14ab9…` (igual à da 1ª live), válida, `art_attestation_required` só como aviso.
- Descrição 3577 bytes com os dois fatos (`--detail`), 14 hashtags minúsculas, 29 tags (454 de 500 caracteres).

## Pendente
- `daily 'live ativa' --session-id 2026-12-08-2` só com a ordem do dono, com a transmissão já no ar. O comando vincula a transmissão **ativa**; se a 1ª (`l78A3j86HPg`) ainda constar como ativa, ele recusa com "multiple active broadcasts" sem escrever nada.
- Trocar o título refaz o pacote e solta a capa: reanexar depois.
- Depois da live: `daily 'live finalizada' --session-id 2026-12-08-2` (Short: máximo 1 por dia; conferir `daily status`).
- Sessão `2026-12-08-1` seguia em `POST_PROCESSING` às 20:57 (um `live finalizada --no-publish --trecho …` de outro processo rodou das 20:44 às ~20:5x); não foi tocada por esta spec.
- Descrição abaixo do alvo de ~5000 bytes (pendência conhecida das specs 008 e 011).

## live ativa (2026-12-08 23:34 BRT, ordem do dono)
- `daily 'live ativa' --session-id 2026-12-08-2` → status `VERIFIED`, live `SMIB29g0i5s`, capa `custom`, readback de metadados e de capa conferidos, snapshot gravado, sessão em `LIVE_ACTIVE`. Se interrompido, retomar a mesma sessão/ordem; não registrar segunda ordem.
- Próximo: ao terminar a live, `daily 'live finalizada' --session-id 2026-12-08-2` (conferir `daily status` antes: máximo 1 Short por dia, e a sessão `2026-12-08-1` ainda estava em `POST_PROCESSING`).

## Prompt de retomada
"Retome specs/012-live-2026-12-08-segunda/handoff.md: sessão 2026-12-08-2 em LIVE_ACTIVE (live SMIB29g0i5s, pacote aplicado e verificado); ao fim da live, `live finalizada --session-id 2026-12-08-2`."

## Queda de energia (2026-12-08 23:41) e reaplicação
- A live `SMIB29g0i5s` (sessão `2026-12-08-2`) caiu após 7 min; a sessão 2 continua `LIVE_ACTIVE` e aberta, sem encerrar. Uma sessão não pode ser reaplicada a outra transmissão.
- Sessão nova `2026-12-08-3` preparada (mesmo cenário, título e capa) e `live ativa` (ordem do dono, ~23:44) → `VERIFIED`, live `ngPXlF4IoDc`, readback de metadados e capa conferidos, `LIVE_ACTIVE`.
- Próximo: `daily 'live finalizada' --session-id 2026-12-08-3`. Encerrar também a sessão 2 com `--so-encerrar` (7 min, sem Short). Sempre passar `--session-id`: há sessões abertas em paralelo.

## 3ª queda e sessão 4 (2026-12-08 23:4x)
- Live `ngPXlF4IoDc` (sessão 3) durou 20 s. Sessão `2026-12-08-4` preparada (mesmo título e capa) e `live ativa` (ordem do dono) na live `cx6lFpwg_0k`: as duas primeiras tentativas deram `PENDING` (escrita feita, readback não bateu, gateway restaurou o original "LIVE"; provável atraso logo após a live abrir); a 3ª, mesma sessão/ordem, deu `VERIFIED` (metadados e capa).
- Sessões abertas: 2 (`SMIB29g0i5s`, 7 min), 3 (`ngPXlF4IoDc`, 20 s) e 4 (`cx6lFpwg_0k`, ativa). Ao fim: `daily 'live finalizada' --session-id 2026-12-08-4`; encerrar 2 e 3 com `--so-encerrar`. Sempre passar `--session-id`.

## live finalizada da sessão 4 e decisão sobre o Short (2026-12-09 ~04:00)
- Sessões 2 e 3 encerradas com `--so-encerrar` (sem VOD, sem Short). Sessão 4: 1ª rodada estourou 25 min no download do VOD (live de 2h55); 2ª rodada (timeout 90 min) retomou o `.part` e fechou: VOD 10486 s, 1080p60, 5,99 GB, sem blockers, 12 capítulos em `media/chapters.txt`. Resultado `PUBLICAÇÃO_PROCESSADA` com `shorts: SEM_TRECHOS_ELEGÍVEIS` (shortfall 1), nada agendado, `social/` vazia, `publicar` → `SEM_CANDIDATOS_ELEGÍVEIS`. Sessão em `POST_PROCESSING`.
- Revisão por quadros (dono deu liberdade): picos de áudio em 00:06:00, 00:24:00, 00:28:50, 1:12:05, 1:19:20 e a janela 1:00:00 mostram conversa, equipamento, carro e deslocamento; nenhum combate. Decisão: não forçar um Short fraco; saldo registrado. O Short do dia 2026-12-09 12:00 (`lJHL3fUj-74`) já ocupa o slot.
- Para ter Short desta live: dono indica `--trecho HH:MM:SS-HH:MM:SS` (3 s a 3 min), ou revisão de outros picos (não revistos: 1:57:40, 2:12:05, 2:41:20).

## Segunda tentativa de Short da sessão 4 (2026-12-09 ~04:30)
- Revistos mais picos (0:10:35, 0:42:25, 1:44:05, 1:57:40, 2:12:05, 2:41:20): só cenas de primeiros socorros/equipamento, sem combate. Cena escolhida: `00:42:11-00:42:42` (socorrista cura companheiro com ferimento no peito, neve). `live finalizada --trecho` renderizou o Short (candidato `0bfc32f4893d133ebdc3`, slot 2026-12-10 12:00 BRT) mas `publicar` bloqueou: título provisório ("aguardando revisão editorial") exige revisão; trecho do dono sem fala dentro não gera título.
- `reviewed-scenes.json` não resolve: `_rank_short_moments` (`daily_media.py:781-787`) só aceita cenas COMBAT/EXPLOSION/DEATH/HUMOR; não fingi tipo. Arquivo removido; `owner_segments` da sessão foi limpo (`[]`), então hoje `preparar os shorts` dá `SEM_TRECHOS_ELEGÍVEIS`.
- Saídas: (a) dono escolhe `--trecho` com fala nítida (título sai da fala, como no Short de 12-07); (b) pequena mudança de código para aceitar título do dono num trecho do dono (precisa de ordem/OK). Nada publicado na sessão 4.

## Short publicado (2026-12-09 ~04:32, OK do dono: "Título do dono no código")
- Código: novo `--titulo-short` (junto de `--trecho`) → `context.owner_short_title` (`DailyWorkflow.set_owner_short_title`); em `daily_media.py` o título do dono passa por `build_media_metadata` como resumo observado, só para trecho do dono em Short. Teste novo em `tests/unit/test_daily_media_service.py`; 111 testes passam. Nada commitado.
- `live finalizada --session-id 2026-12-08-4 --trecho 00:42:11-00:42:42 --titulo-short '…'` → `SCHEDULED`, video `qGRGSsB12iQ`, 32 s, capa de Short aplicada, agendado 2026-12-10 12:00 BRT, sessão `CLEANED`.
- Título: "Socorro na neve: curando um companheiro com ferimento no peito #armareforger #gaming #milsim #ps5".
- Tarefa manual do Studio: "Vídeo relacionado" → https://youtu.be/cx6lFpwg_0k em https://studio.youtube.com/video/qGRGSsB12iQ/edit.
- Reel/TikTok (manual): `storage/live_sessions/2026-12-08-4/social/0bfc32f4893d133ebdc3.mp4`.
